//! AI provider keys in Windows Credential Manager, for the signed-in user on this computer only.
//!
//! Windows does not tie a key to one program: other programs of the signed-in user can read it. This program still
//! answers only the running app. Compiled for Windows here; not run on a Windows computer yet.

use super::{KeyError, Store};
use std::path::PathBuf;
use std::ptr::null_mut;
use windows_sys::Win32::Foundation::{
    CloseHandle, GetLastError, ERROR_NOT_FOUND, FILETIME, HANDLE, INVALID_HANDLE_VALUE,
};
use windows_sys::Win32::Security::Credentials::{
    CredDeleteW, CredEnumerateW, CredFree, CredReadW, CredWriteW, CREDENTIALW, CRED_PERSIST_LOCAL_MACHINE,
    CRED_TYPE_GENERIC,
};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::Threading::{
    OpenProcess, QueryFullProcessImageNameW, PROCESS_QUERY_LIMITED_INFORMATION,
};

pub struct CredentialManager {
    service: String,
}

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

/// SAFETY: `text` must be null or point to a string that ends with a zero.
unsafe fn text_at(text: *const u16) -> String {
    if text.is_null() {
        return String::new();
    }
    let length = (0..).take_while(|&i| *text.add(i) != 0).count();
    String::from_utf16_lossy(std::slice::from_raw_parts(text, length))
}

fn not_found() -> bool {
    // SAFETY: reads this thread's last error code.
    unsafe { GetLastError() == ERROR_NOT_FOUND }
}

impl CredentialManager {
    pub fn open(service: String) -> Result<Self, KeyError> {
        Ok(Self { service })
    }

    fn target(&self, name: &str) -> Vec<u16> {
        wide(&format!("{}/{name}", self.service))
    }
}

impl Store for CredentialManager {
    fn list(&self) -> Result<Vec<String>, KeyError> {
        let filter = wide(&format!("{}/*", self.service));
        let (mut count, mut found) = (0u32, null_mut::<*mut CREDENTIALW>());
        // SAFETY: the filter ends with a zero; Windows fills count and found, freed below.
        unsafe {
            if CredEnumerateW(filter.as_ptr(), 0, &mut count, &mut found) == 0 {
                return if not_found() { Ok(vec![]) } else { Err(KeyError::Failed) };
            }
            let names = (0..count as usize)
                .filter_map(|i| {
                    let target = text_at((**found.add(i)).TargetName);
                    target.strip_prefix(&self.service)?.strip_prefix('/').map(str::to_string)
                })
                .collect();
            CredFree(found.cast());
            Ok(names)
        }
    }

    fn get(&self, name: &str) -> Result<Option<String>, KeyError> {
        let target = self.target(name);
        let mut found = null_mut::<CREDENTIALW>();
        // SAFETY: the target ends with a zero; Windows fills found, freed below, with a blob of the size it gives.
        unsafe {
            if CredReadW(target.as_ptr(), CRED_TYPE_GENERIC, 0, &mut found) == 0 {
                return if not_found() { Ok(None) } else { Err(KeyError::Failed) };
            }
            let item = &*found;
            let key = if item.CredentialBlob.is_null() {
                vec![]
            } else {
                std::slice::from_raw_parts(item.CredentialBlob, item.CredentialBlobSize as usize).to_vec()
            };
            CredFree(found.cast());
            String::from_utf8(key).map(Some).map_err(|_| KeyError::Failed)
        }
    }

    fn set(&self, name: &str, key: &str) -> Result<(), KeyError> {
        let (mut target, mut account, mut blob) = (self.target(name), wide(name), key.as_bytes().to_vec());
        let item = CREDENTIALW {
            Flags: 0,
            Type: CRED_TYPE_GENERIC,
            TargetName: target.as_mut_ptr(),
            Comment: null_mut(),
            LastWritten: FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 },
            CredentialBlobSize: blob.len() as u32,
            CredentialBlob: blob.as_mut_ptr(),
            Persist: CRED_PERSIST_LOCAL_MACHINE,
            AttributeCount: 0,
            Attributes: null_mut(),
            TargetAlias: null_mut(),
            UserName: account.as_mut_ptr(),
        };
        // SAFETY: every pointer in the item outlives the call. An item with the same name is replaced.
        if unsafe { CredWriteW(&item, 0) } == 0 { Err(KeyError::Failed) } else { Ok(()) }
    }

    fn remove(&self, name: &str) -> Result<(), KeyError> {
        let target = self.target(name);
        // SAFETY: the target ends with a zero.
        if unsafe { CredDeleteW(target.as_ptr(), CRED_TYPE_GENERIC, 0) } == 0 && !not_found() {
            return Err(KeyError::Failed);
        }
        Ok(())
    }
}

pub fn parent_of(pid: u32) -> Option<u32> {
    // SAFETY: the entry is plain data that carries its own size; the snapshot is closed below.
    unsafe {
        let snapshot: HANDLE = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if snapshot == INVALID_HANDLE_VALUE {
            return None;
        }
        let mut entry: PROCESSENTRY32W = std::mem::zeroed();
        entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
        let mut more = Process32FirstW(snapshot, &mut entry);
        let mut parent = None;
        while more != 0 && parent.is_none() {
            if entry.th32ProcessID == pid && entry.th32ParentProcessID != 0 {
                parent = Some(entry.th32ParentProcessID);
            }
            more = Process32NextW(snapshot, &mut entry);
        }
        CloseHandle(snapshot);
        parent
    }
}

pub fn program_of(pid: u32) -> Option<PathBuf> {
    // SAFETY: the buffer is as long as the size given; the handle is closed below.
    unsafe {
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if process.is_null() {
            return None;
        }
        let mut buffer = vec![0u16; 32_768];
        let mut length = buffer.len() as u32;
        let read = QueryFullProcessImageNameW(process, 0, buffer.as_mut_ptr(), &mut length);
        CloseHandle(process);
        (read != 0).then(|| PathBuf::from(String::from_utf16_lossy(&buffer[..length as usize])))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saves_replaces_and_removes_a_credential() {
        let store = CredentialManager::open(format!("Cortex Case test {}", std::process::id())).unwrap();
        let name = "provider:OPENAI_API_KEY";
        assert_eq!(store.list(), Ok(vec![]));
        assert_eq!(store.get(name), Ok(None));
        store.set(name, "synthetic-one").unwrap();
        store.set(name, "synthetic-two").unwrap();
        assert_eq!(store.get(name), Ok(Some("synthetic-two".into())));
        assert_eq!(store.list(), Ok(vec![name.to_string()]));
        store.remove(name).unwrap();
        store.remove(name).unwrap();
        assert_eq!(store.get(name), Ok(None));
    }
}
