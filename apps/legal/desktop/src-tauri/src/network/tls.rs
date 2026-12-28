//! The encrypted connection: TLS 1.3 only, a certificate on both sides, and nothing remembered between connections, so
//! each one proves both sides again. There is no certificate authority. The signature in the handshake proves that the
//! other side has the key of the certificate it shows; the certificate's fingerprint says who that is.

use super::identity::{fingerprint, Fingerprint, Identity};
use super::invite::{short, ShortPrint};
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::client::Resumption;
use rustls::crypto::{verify_tls13_signature, CryptoProvider, WebPkiSupportedAlgorithms};
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::server::danger::{ClientCertVerified, ClientCertVerifier};
use rustls::server::NoServerSessionStorage;
use rustls::version::TLS13;
use rustls::{
    CertificateError, ClientConfig, CommonState, DigitallySignedStruct, DistinguishedName, Error, ServerConfig, SignatureScheme,
};
use socket2::{SockRef, TcpKeepalive};
use std::sync::Arc;
use std::time::Duration;
use tokio::net::TcpStream;

/// The window's traffic, for allowed computers only.
pub const TUNNEL: &[u8] = b"cortex-share/1";
/// Handing in an invite code.
pub const PAIR: &[u8] = b"cortex-pair/1";

/// Which certificate the other side must show.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pin {
    Full(Fingerprint),
    /// From an invite code. After pairing the full one is kept.
    Short(ShortPrint),
}

impl Pin {
    fn fits(&self, certificate: &CertificateDer<'_>) -> bool {
        let shown = fingerprint(certificate);
        match self {
            Pin::Full(wanted) => shown == *wanted,
            Pin::Short(wanted) => short(&shown) == *wanted,
        }
    }
}

/// The one the updater uses too. It is marked deprecated only because it has no post-quantum key exchange; the
/// library's other provider is not in this build.
#[allow(deprecated)]
fn provider() -> Arc<CryptoProvider> {
    Arc::new(rustls::crypto::ring::default_provider())
}

pub fn server(identity: &Identity) -> Result<ServerConfig, Error> {
    let provider = provider();
    let mut config = ServerConfig::builder_with_provider(provider.clone())
        .with_protocol_versions(&[&TLS13])?
        .with_client_cert_verifier(Arc::new(AnyCertificate(signatures(&provider))))
        .with_single_cert(vec![identity.certificate.clone()], identity.key.clone_key())?;
    config.alpn_protocols = vec![TUNNEL.to_vec(), PAIR.to_vec()];
    config.session_storage = Arc::new(NoServerSessionStorage {});
    config.send_tls13_tickets = 0;
    config.max_early_data_size = 0;
    Ok(config)
}

pub fn client(identity: &Identity, pin: Pin, protocol: &[u8]) -> Result<ClientConfig, Error> {
    let provider = provider();
    let mut config = ClientConfig::builder_with_provider(provider.clone())
        .with_protocol_versions(&[&TLS13])?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(PinnedCertificate { pin, signatures: signatures(&provider) }))
        .with_client_auth_cert(vec![identity.certificate.clone()], identity.key.clone_key())?;
    config.alpn_protocols = vec![protocol.to_vec()];
    config.resumption = Resumption::disabled();
    config.enable_early_data = false;
    config.enable_sni = false;
    Ok(config)
}

/// Required by the library and never sent: the certificate is known by its fingerprint, not by a name.
pub fn no_name() -> ServerName<'static> {
    ServerName::try_from("cortex-case.invalid").expect("a valid name")
}

/// The other side's fingerprint, once the handshake is done.
pub fn peer(connection: &CommonState) -> Option<Fingerprint> {
    connection.peer_certificates().and_then(|chain| chain.first()).map(fingerprint)
}

/// Notices within minutes that the other computer has gone, without ever ending a connection that is only quiet.
pub fn prepare(socket: &TcpStream) {
    let _ = socket.set_nodelay(true);
    let probes = TcpKeepalive::new().with_time(Duration::from_secs(60)).with_interval(Duration::from_secs(15));
    let _ = SockRef::from(socket).set_tcp_keepalive(&probes);
}

fn signatures(provider: &CryptoProvider) -> WebPkiSupportedAlgorithms {
    provider.signature_verification_algorithms
}

fn only_tls13() -> Error {
    Error::General("only TLS 1.3 is spoken here".into())
}

/// Asks for a certificate and checks that its key is there. Whether this computer is allowed is decided right after the
/// handshake, for every connection, because an unknown one may still hand in an invite code.
#[derive(Debug)]
struct AnyCertificate(WebPkiSupportedAlgorithms);

impl ClientCertVerifier for AnyCertificate {
    fn root_hint_subjects(&self) -> &[DistinguishedName] {
        &[]
    }

    fn verify_client_cert(&self, _: &CertificateDer<'_>, _: &[CertificateDer<'_>], _: UnixTime) -> Result<ClientCertVerified, Error> {
        Ok(ClientCertVerified::assertion())
    }

    fn verify_tls12_signature(
        &self,
        _: &[u8],
        _: &CertificateDer<'_>,
        _: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, Error> {
        Err(only_tls13())
    }

    fn verify_tls13_signature(
        &self,
        message: &[u8],
        certificate: &CertificateDer<'_>,
        signature: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, Error> {
        verify_tls13_signature(message, certificate, signature, &self.0)
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.0.supported_schemes()
    }
}

#[derive(Debug)]
struct PinnedCertificate {
    pin: Pin,
    signatures: WebPkiSupportedAlgorithms,
}

impl ServerCertVerifier for PinnedCertificate {
    fn verify_server_cert(
        &self,
        certificate: &CertificateDer<'_>,
        _: &[CertificateDer<'_>],
        _: &ServerName<'_>,
        _: &[u8],
        _: UnixTime,
    ) -> Result<ServerCertVerified, Error> {
        if self.pin.fits(certificate) {
            Ok(ServerCertVerified::assertion())
        } else {
            Err(Error::InvalidCertificate(CertificateError::ApplicationVerificationFailure))
        }
    }

    fn verify_tls12_signature(
        &self,
        _: &[u8],
        _: &CertificateDer<'_>,
        _: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, Error> {
        Err(only_tls13())
    }

    fn verify_tls13_signature(
        &self,
        message: &[u8],
        certificate: &CertificateDer<'_>,
        signature: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, Error> {
        verify_tls13_signature(message, certificate, signature, &self.signatures)
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        self.signatures.supported_schemes()
    }
}

/// True when the other side showed a certificate other than the one expected.
pub fn is_another_computer(error: &std::io::Error) -> bool {
    matches!(
        error.get_ref().and_then(|e| e.downcast_ref::<Error>()),
        Some(Error::InvalidCertificate(CertificateError::ApplicationVerificationFailure))
    )
}
