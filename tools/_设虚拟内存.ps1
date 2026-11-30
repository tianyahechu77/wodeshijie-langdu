$out = "D:\Hermes\我的世界聊天朗读工具\logs\pagefile.txt"
"开始" | Out-File $out -Encoding utf8
try {
    $cs = Get-CimInstance Win32_ComputerSystem
    if ($cs.AutomaticManagedPagefile) {
        Set-CimInstance -InputObject $cs -Property @{AutomaticManagedPagefile = $false}
        "已关闭自动管理" | Out-File $out -Encoding utf8 -Append
    }
    $pf = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like "*pagefile.sys" }
    if ($pf) {
        Set-CimInstance -InputObject $pf -Property @{InitialSize = 8192; MaximumSize = 16384}
        "已改为 8192 / 16384" | Out-File $out -Encoding utf8 -Append
    } else {
        New-CimInstance -ClassName Win32_PageFileSetting -Property @{Name = "C:\pagefile.sys"; InitialSize = 8192; MaximumSize = 16384} | Out-Null
        "已新建 8192 / 16384" | Out-File $out -Encoding utf8 -Append
    }
    $now = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like "*pagefile.sys" }
    "当前: $($now.Name) 初始=$($now.InitialSize) 最大=$($now.MaximumSize)" | Out-File $out -Encoding utf8 -Append
    "结果=成功" | Out-File $out -Encoding utf8 -Append
} catch {
    "结果=失败: $($_.Exception.Message)" | Out-File $out -Encoding utf8 -Append
}
