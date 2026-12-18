# VPN 保留 + 连板流量走物理网卡：加/删 /32 例外路由（需管理员）
#
# 背景（一手，2026-12-18）：outline-tap0 VPN 注入大量比物理网卡更具体的路由劫持 RFC1918，
#   其中 192.168.1.0/25 与 192.168.1.128/25 → 2.0.0.4（metric 0）覆盖了整个 192.168.1.0/24，
#   物理 WLAN 的 192.168.1.0/24 路由 metric 256 ⇒ 到板的流量全被吞进 VPN。
# 方案（权威依据：Microsoft Learn route 命令 + Windows split-tunnel 例外路由实践，2026-12-18 查证）：
#   不动 VPN 配置、不关 VPN，只针对板的 IP 加一条 /32 主机路由指向物理网关 192.168.1.1（WLAN if 11）。
#   Windows 最长前缀匹配 ⇒ /32 胜过 VPN 的 /25，板流量走 WLAN，其余流量继续走 VPN。
# 安全：本脚本只 add/delete 一条非持久路由（不加 -p），重启/VPN重连自动失效；带 --rollback 回滚。
# 注意：本脚本必须由用户以管理员身份运行（当前 agent shell 非管理员，不擅自动路由）。

param(
    [Parameter(Mandatory=$true)][string]$BoardIp,      # 板当前 IP（先从 BLE net.status 读出）
    [string]$Gateway = "192.168.1.1",                  # 物理 WLAN 网关（一手确认）
    [int]$IfIndex = 11,                                # WLAN 接口索引（一手确认）
    [switch]$Rollback,
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if ($VerifyOnly) {
    Write-Output "=== 当前到板 IP 的路由决策 ==="
    $r = Find-NetRoute -RemoteIPAddress $BoardIp -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($r) {
        $r | Select-Object IPAddress, DestinationPrefix, NextHop, InterfaceIndex, RouteMetric | Format-List
        Write-Output ("实际出接口索引=" + $r.InterfaceIndex + " (11=WLAN物理, 21=outline-tap0 VPN)")
    } else {
        Write-Output "NO_ROUTE_FOUND"
    }
    Write-Output "=== 现存该 /32 路由 ==="
    Get-NetRoute -DestinationPrefix "$BoardIp/32" -ErrorAction SilentlyContinue | Select-Object DestinationPrefix,NextHop,InterfaceIndex,RouteMetric | Format-Table -AutoSize
    exit 0
}

if (-not $isAdmin) {
    Write-Error "NEED_ADMIN: 请以管理员身份运行 PowerShell 后再执行本脚本（agent 当前非管理员，不会擅自提权/改路由）"
    exit 2
}

if ($Rollback) {
    Write-Output "=== 回滚：删除 /32 例外路由 $BoardIp/32 ==="
    $existing = Get-NetRoute -DestinationPrefix "$BoardIp/32" -InterfaceIndex $IfIndex -ErrorAction SilentlyContinue
    if ($existing) {
        Remove-NetRoute -DestinationPrefix "$BoardIp/32" -InterfaceIndex $IfIndex -Confirm:$false
        Write-Output "ROLLBACK_OK 已删除"
    } else {
        Write-Output "ROLLBACK_NOOP 不存在该路由"
    }
} else {
    Write-Output "=== 添加例外路由: $BoardIp/32 via $Gateway if $IfIndex ==="
    $existing = Get-NetRoute -DestinationPrefix "$BoardIp/32" -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Output "路由已存在，先删除旧项以确保幂等"
        $existing | Remove-NetRoute -Confirm:$false
    }
    New-NetRoute -DestinationPrefix "$BoardIp/32" -NextHop $Gateway -InterfaceIndex $IfIndex -RouteMetric 1 -PolicyStore ActiveStore | Out-Null
    Write-Output "ADD_OK 已添加（非持久，重启/VPN重连失效）"
}

Write-Output "=== 验证出接口 ==="
$r = Find-NetRoute -RemoteIPAddress $BoardIp -ErrorAction SilentlyContinue | Select-Object -First 1
if ($r) {
    $r | Select-Object IPAddress, DestinationPrefix, NextHop, InterfaceIndex, RouteMetric | Format-List
    if ($r.InterfaceIndex -eq $IfIndex) {
        Write-Output "VERIFY_PASS 板流量已走物理网卡 $IfIndex"
    } else {
        Write-Warning "VERIFY_WARN 出接口=$($r.InterfaceIndex) 非预期 $IfIndex"
    }
}
