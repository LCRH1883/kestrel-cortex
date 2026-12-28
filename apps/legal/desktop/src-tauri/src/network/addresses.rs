//! Which addresses belong to a local network, and which of them this computer has.

use std::net::{IpAddr, Ipv4Addr, UdpSocket};

/// Sharing is for the local network: anyone from elsewhere is turned away before a handshake.
pub fn is_private(address: IpAddr) -> bool {
    match address {
        IpAddr::V4(a) => a.is_private() || a.is_link_local() || a.is_loopback(),
        IpAddr::V6(a) => match a.to_ipv4_mapped() {
            Some(inner) => is_private(IpAddr::V4(inner)),
            None => a.is_loopback() || (a.segments()[0] & 0xfe00) == 0xfc00 || (a.segments()[0] & 0xffc0) == 0xfe80,
        },
    }
}

/// This computer's addresses on local networks, the most likely one first.
pub fn own() -> Vec<Ipv4Addr> {
    let mut found: Vec<Ipv4Addr> = Vec::new();
    for address in system::addresses() {
        if is_private(address.into()) && !address.is_loopback() && !found.contains(&address) {
            found.push(address);
        }
    }
    let usual = towards_the_internet();
    found.sort_by_key(|a| (Some(*a) != usual, a.is_link_local()));
    found
}

/// The address this computer would use to go out. Nothing is sent: UDP only looks up the route.
fn towards_the_internet() -> Option<Ipv4Addr> {
    let socket = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0)).ok()?;
    socket.connect((Ipv4Addr::new(192, 0, 2, 1), 9)).ok()?;
    match socket.local_addr().ok()?.ip() {
        IpAddr::V4(address) => Some(address),
        IpAddr::V6(_) => None,
    }
}

#[cfg(unix)]
mod system {
    use std::ffi::CStr;
    use std::net::Ipv4Addr;

    /// Networks inside this computer (containers, virtual machines) and VPNs, where no other computer of the office is.
    const INSIDE: &[&str] = &[
        "docker", "br-", "veth", "virbr", "vmnet", "vboxnet", "bridge", "awdl", "llw", "utun", "tun", "tap", "wg", "zt", "cni",
        "podman",
    ];

    pub fn addresses() -> Vec<Ipv4Addr> {
        let mut out = Vec::new();
        let mut list: *mut libc::ifaddrs = std::ptr::null_mut();
        // SAFETY: getifaddrs fills `list`, which is read only until freeifaddrs; every pointer in it is checked for
        // null, and an address is read as IPv4 only when its family says so.
        unsafe {
            if libc::getifaddrs(&mut list) != 0 {
                return out;
            }
            let mut next = list;
            while let Some(entry) = next.as_ref() {
                next = entry.ifa_next;
                if entry.ifa_addr.is_null() || i32::from((*entry.ifa_addr).sa_family) != libc::AF_INET {
                    continue;
                }
                let flags = entry.ifa_flags as i32;
                let name = CStr::from_ptr(entry.ifa_name).to_string_lossy();
                let up = flags & libc::IFF_UP != 0 && flags & libc::IFF_RUNNING != 0;
                let aside = flags & (libc::IFF_LOOPBACK | libc::IFF_POINTOPOINT) != 0;
                if up && !aside && !INSIDE.iter().any(|start| name.starts_with(start)) {
                    let address = std::ptr::read_unaligned(entry.ifa_addr.cast::<libc::sockaddr_in>());
                    out.push(Ipv4Addr::from(u32::from_be(address.sin_addr.s_addr)));
                }
            }
            libc::freeifaddrs(list);
        }
        out
    }
}

#[cfg(windows)]
mod system {
    use std::net::Ipv4Addr;
    use windows_sys::Win32::Foundation::{ERROR_BUFFER_OVERFLOW, ERROR_SUCCESS};
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        GetAdaptersAddresses, GAA_FLAG_INCLUDE_GATEWAYS, GAA_FLAG_SKIP_ANYCAST, GAA_FLAG_SKIP_DNS_SERVER, GAA_FLAG_SKIP_MULTICAST,
        IP_ADAPTER_ADDRESSES_LH,
    };
    use windows_sys::Win32::NetworkManagement::Ndis::IfOperStatusUp;
    use windows_sys::Win32::Networking::WinSock::{AF_INET, SOCKADDR_IN};

    const ETHERNET: u32 = 6;
    const WIFI: u32 = 71;

    /// Networks with a router first: the ones Windows makes for virtual machines have none.
    pub fn addresses() -> Vec<Ipv4Addr> {
        let flags = GAA_FLAG_INCLUDE_GATEWAYS | GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER;
        let mut size: u32 = 16 * 1024;
        for _ in 0..4 {
            // u64 for the alignment the list needs.
            let mut buffer = vec![0u64; size.div_ceil(8) as usize];
            let list = buffer.as_mut_ptr().cast::<IP_ADAPTER_ADDRESSES_LH>();
            // SAFETY: `list` has room for `size` bytes, which Windows does not exceed.
            match unsafe { GetAdaptersAddresses(u32::from(AF_INET), flags, std::ptr::null(), list, &mut size) } {
                // SAFETY: Windows filled the list, and `buffer` outlives the reading.
                ERROR_SUCCESS => return unsafe { read(list) },
                ERROR_BUFFER_OVERFLOW => continue, // `size` now says how much it needs
                _ => break,
            }
        }
        Vec::new()
    }

    unsafe fn read(list: *const IP_ADAPTER_ADDRESSES_LH) -> Vec<Ipv4Addr> {
        let mut found = Vec::new();
        let mut next = list;
        while let Some(adapter) = next.as_ref() {
            next = adapter.Next;
            if adapter.OperStatus != IfOperStatusUp || !matches!(adapter.IfType, ETHERNET | WIFI) {
                continue;
            }
            let mut address = adapter.FirstUnicastAddress;
            while let Some(entry) = address.as_ref() {
                address = entry.Next;
                let socket = entry.Address.lpSockaddr;
                if !socket.is_null() && (*socket).sa_family == AF_INET {
                    let ip = std::ptr::read_unaligned(socket.cast::<SOCKADDR_IN>()).sin_addr.S_un.S_addr;
                    found.push((adapter.FirstGatewayAddress.is_null(), Ipv4Addr::from(u32::from_be(ip))));
                }
            }
        }
        found.sort_by_key(|(no_router, _)| *no_router);
        found.into_iter().map(|(_, ip)| ip).collect()
    }
}
