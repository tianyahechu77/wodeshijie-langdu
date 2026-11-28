# 系统级“随游戏启动”监听：用 WMI 永久事件订阅，在 Minecraft.Windows.exe 创建时
# 触发用户级计划任务 MC聊天朗读_随游戏（任务在你的桌面会话里跑，能截屏）。
# 需要管理员权限执行一次；日常不常驻任何进程。
param([ValidateSet('install', 'uninstall', 'check')][string]$Action = 'install')

# 没有管理员权限就自己申请提权重开
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $PSCommandPath, $Action)
    exit
}

$ErrorActionPreference = 'Continue'
$log = Join-Path $PSScriptRoot 'wmi.log'
function L($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Tee-Object -FilePath $log -Append }

$ns = 'root/subscription'
$GameName = 'Minecraft.Windows.exe'
$TaskName = 'MC聊天朗读_随游戏'
$FilterName = "MCReadChat_监听_$GameName"
$ConsumerName = 'MCReadChat_启动朗读器'
$query = "SELECT * FROM __InstanceCreationEvent WITHIN 5 WHERE TargetInstance ISA 'Win32_Process' AND TargetInstance.Name = '$GameName'"

function Remove-All {
    Get-CimInstance -Namespace $ns -Class __FilterToConsumerBinding -ErrorAction SilentlyContinue |
        Where-Object { $_.Filter -like "*$FilterName*" } |
        ForEach-Object { Remove-CimInstance -InputObject $_ -ErrorAction SilentlyContinue }
    Get-CimInstance -Namespace $ns -Class CommandLineEventConsumer -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -eq $ConsumerName } |
        ForEach-Object { Remove-CimInstance -InputObject $_ -ErrorAction SilentlyContinue }
    Get-CimInstance -Namespace $ns -Class __EventFilter -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -eq $FilterName } |
        ForEach-Object { Remove-CimInstance -InputObject $_ -ErrorAction SilentlyContinue }
}

switch ($Action) {
    'install' {
        Remove-All
        $filter = Set-CimInstance -Namespace $ns -Class __EventFilter -Property @{
            Name           = $FilterName
            EventNamespace = 'root/cimv2'
            QueryLanguage  = 'WQL'
            Query          = $query
        } -ErrorAction Stop
        $consumer = Set-CimInstance -Namespace $ns -Class CommandLineEventConsumer -Property @{
            Name                = $ConsumerName
            ExecutablePath      = Join-Path $env:SystemRoot 'System32\schtasks.exe'
            CommandLineTemplate = "/run /tn `"$TaskName`""
            RunInteractively    = $false
        } -ErrorAction Stop
        $binding = Set-CimInstance -Namespace $ns -Class __FilterToConsumerBinding -Property @{
            Filter   = $filter
            Consumer = $consumer
        } -ErrorAction Stop
        L "已安装 WMI 监听：$GameName → schtasks /run /tn `"$TaskName`""
        'on' | Set-Content -Path (Join-Path $PSScriptRoot '跟随启动状态.txt') -Encoding UTF8
    }
    'uninstall' {
        Remove-All
        L '已移除 WMI 监听'
        'off' | Set-Content -Path (Join-Path $PSScriptRoot '跟随启动状态.txt') -Encoding UTF8
    }
    'check' {
        $f = Get-CimInstance -Namespace $ns -Class __EventFilter -ErrorAction SilentlyContinue | Where-Object Name -eq $FilterName
        $c = Get-CimInstance -Namespace $ns -Class CommandLineEventConsumer -ErrorAction SilentlyContinue | Where-Object Name -eq $ConsumerName
        $b = Get-CimInstance -Namespace $ns -Class __FilterToConsumerBinding -ErrorAction SilentlyContinue | Where-Object { $_.Filter -like "*$FilterName*" }
        L ("过滤器: {0} | 消费者: {1} | 绑定: {2} | 查询: {3}" -f [bool]$f, [bool]$c, [bool]$b, $query)
    }
}
