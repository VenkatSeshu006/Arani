use super::*;
use windows_sys::Win32::{
    NetworkManagement::IpHelper::*, Storage::FileSystem::GetDiskFreeSpaceExW,
    System::Threading::GetSystemTimes,
};

#[derive(Default)]
pub struct Metrics {
    pub gauges: [Option<u32>; 4],
    pub windows: Vec<(HWND, String)>,
    pub rates: Vec<u64>,
    pub traffic: (u64, u64),
    pub adapters: usize,
    prev: Option<(u64, u64)>,
    net: Option<(u64, u64, u64)>,
}
unsafe extern "system" fn collect(hwnd: HWND, data: LPARAM) -> i32 {
    let v = &mut *(data as *mut Vec<(HWND, String)>);
    if IsWindowVisible(hwnd) != 0 && GetWindow(hwnd, GW_OWNER).is_null() {
        let mut buf = [0; 128];
        let len = GetWindowTextW(hwnd, buf.as_mut_ptr(), 128);
        let s = String::from_utf16_lossy(&buf[..len as usize]);
        if !s.is_empty() && s != "Arani Desktop" && s != "Program Manager" {
            v.push((hwnd, s))
        }
    }
    (v.len() < 60) as i32
}
impl Metrics {
    pub fn report(&self) -> String {
        let avg = self.rates.iter().sum::<u64>() / self.rates.len().max(1) as u64;
        let peak = self.rates.iter().max().unwrap_or(&0);
        format!("NETWORK  /  {} active interfaces\n{} samples • average {} KiB/s • peak {} KiB/s\nSession totals across interfaces\nReceived {:.2} MiB   Sent {:.2} MiB",
            self.adapters,self.rates.len(),avg,peak,self.traffic.0 as f64/1048576.,self.traffic.1 as f64/1048576.)
    }
    pub unsafe fn update(&mut self) {
        let mut mem: MEMORYSTATUSEX = zeroed();
        mem.dwLength = size_of::<MEMORYSTATUSEX>() as u32;
        if GlobalMemoryStatusEx(&mut mem) != 0 {
            self.gauges[1] = Some(mem.dwMemoryLoad)
        }
        let (mut total, mut avail) = (0, 0);
        if GetDiskFreeSpaceExW(null(), &mut avail, &mut total, null_mut()) != 0 && total > 0 {
            self.gauges[3] = Some((100. - 100. * avail as f64 / total as f64) as u32)
        }
        let mut t = [zeroed::<FILETIME>(); 3];
        if GetSystemTimes(&mut t[0], &mut t[1], &mut t[2]) != 0 {
            let [idle, k, u] =
                t.map(|f| ((f.dwHighDateTime as u64) << 32) | f.dwLowDateTime as u64);
            if let Some((i, s)) = self.prev.replace((idle, k + u)) {
                let elapsed = (k + u).saturating_sub(s);
                if elapsed > 0 {
                    self.gauges[0] = Some(
                        (100 * elapsed.saturating_sub(idle.saturating_sub(i)) / elapsed) as u32,
                    )
                }
            }
        }
        self.windows.clear();
        EnumWindows(Some(collect), &mut self.windows as *mut _ as isize);
        let mut table = null_mut();
        if GetIfTable2(&mut table) == 0 {
            let rows = std::slice::from_raw_parts(
                std::ptr::addr_of!((*table).Table).cast::<MIB_IF_ROW2>(),
                (*table).NumEntries as usize,
            );
            let mut down = 0u64;
            let mut up = 0u64;
            self.adapters = 0;
            for row in rows.iter().filter(|r| r.Type != 24 && r.OperStatus == 1) {
                self.adapters += 1;
                down = down.saturating_add(row.InOctets);
                up = up.saturating_add(row.OutOctets);
            }
            let sum = down.saturating_add(up);
            FreeMibTable(table.cast());
            let now = GetTickCount64();
            if let Some((prev_down, prev_up, ts)) = self.net.replace((down, up, now)) {
                let before = prev_down.saturating_add(prev_up);
                self.traffic.0 = self
                    .traffic
                    .0
                    .saturating_add(down.saturating_sub(prev_down));
                self.traffic.1 = self.traffic.1.saturating_add(up.saturating_sub(prev_up));
                self.rates.push(
                    sum.saturating_sub(before).saturating_mul(1000) / (now - ts).max(1) / 1024,
                );
                if self.rates.len() > 300 {
                    self.rates.remove(0);
                }
            }
        }
    }
}

// Aggregate each GPU engine over its processes, then show the busiest engine.
pub fn gpu_samples(tx: std::sync::mpsc::Sender<Option<u32>>) {
    use windows_sys::Win32::System::Performance::*;
    unsafe {
        let mut query = 0;
        let mut counter = 0;
        if PdhOpenQueryW(null(), 0, &mut query) != 0 {
            return;
        }
        let path = wide(r"\GPU Engine(*)\Utilization Percentage");
        if PdhAddEnglishCounterW(query, path.as_ptr(), 0, &mut counter) == 0 {
            while PdhCollectQueryData(query) == 0 {
                let (mut bytes, mut count) = (0, 0);
                PdhGetFormattedCounterArrayW(
                    counter,
                    PDH_FMT_DOUBLE,
                    &mut bytes,
                    &mut count,
                    null_mut(),
                );
                let mut engines = std::collections::HashMap::<String, f64>::new();
                if bytes > 0 && bytes < 8_000_000 {
                    let mut storage = vec![0u64; (bytes as usize).div_ceil(8)];
                    let items = storage.as_mut_ptr().cast::<PDH_FMT_COUNTERVALUE_ITEM_W>();
                    if PdhGetFormattedCounterArrayW(
                        counter,
                        PDH_FMT_DOUBLE,
                        &mut bytes,
                        &mut count,
                        items,
                    ) == 0
                    {
                        for item in std::slice::from_raw_parts(items, count as usize) {
                            if item.FmtValue.CStatus > 1 || item.szName.is_null() {
                                continue;
                            }
                            let mut n = 0;
                            while *item.szName.add(n) != 0 {
                                n += 1;
                            }
                            let name = String::from_utf16_lossy(std::slice::from_raw_parts(
                                item.szName,
                                n,
                            ));
                            if let Some((_, engine)) = name.split_once("_luid_") {
                                *engines.entry(engine.into()).or_default() +=
                                    item.FmtValue.Anonymous.doubleValue;
                            }
                        }
                    }
                }
                let busy = engines
                    .into_values()
                    .reduce(f64::max)
                    .map(|v| v.round().clamp(0., 100.) as u32);
                if tx.send(busy).is_err() {
                    break;
                }
                std::thread::sleep(std::time::Duration::from_secs(2));
            }
        }
        PdhCloseQuery(query);
    }
}
