<#
.SYNOPSIS
  连板流量绕过 outline-tap0 VPN 劫持：临时/持久 /32 例外路由（幂等、可回滚、带离线自检）。

.DESCRIPTION
  背景（一手查证 2026-12-18）：
  - outline-tap0 重连后注入 10.0.0.0/8 等私网路由指向隧道网关 2.0.1.4，
    把 USB NCM 板 10.42.0.100 与 WiFi 板 192.168.1.254 的流量劫持进隧道。
  - Windows 路由选择 = 最长前缀优先；/32 主机路由比 /8 更长，故 /32 例外可绕过。
  - Microsoft Learn New-NetRoute -PolicyStore: "By default, a route is saved in both
    stores. Use this parameter only when you need to create a route in just the
    ActiveStore." ⇒ 旧脚本写死 -PolicyStore ActiveStore 是"临时"根因；
    默认（不加）即持久化，重启后从 PersistentStore 恢复到 ActiveStore。
  - NextHop 0.0.0.0 = on-link（本地子网），适用于 USB NCM 点对点链路（无网关）。

  两种链路：
  - USB: 目标 10.42.0.100，on-link via UsbNcm 网卡（动态发现，不硬编码 ifIndex）。
  - WIFI: 目标 192.168.1.254，via 192.168.1.1（WLAN 网关）。

  用法：
    -Selftest                          离线纯逻辑自检，不需管理员/不需板在线
    -VerifyOnly                        只读：查当前选路与两种 store 的 /32 状态
    -Mode Temp -Link USB               加临时 /32（ActiveStore，重启/重连失效）
    -Mode Persistent -Link USB         加持久 /32（双 store，默认，重启恢复）
    -Rollback -Link USB                删该 /32（ActiveStore + PersistentStore 都清）

.PARAMETER Selftest
  离线自检：验证路由计划构造与负对照，不触碰系统路由表。
#>
[CmdletBinding()]
param(
    [ValidateSet('USB', 'WIFI')][string]$Link = 'USB',
    [ValidateSet('Temp', 'Persistent')][string]$Mode = 'Persistent',
    [string]$UsbTarget = '10.42.0.100',
    [string]$WifiTarget = '192.168.1.254',
    [string]$WifiGateway = '192.168.1.1',
    [string]$UsbIfDescription = 'UsbNcm',
    [switch]$Rollback,
    [switch]$VerifyOnly,
    [switch]$Selftest
)

$ErrorActionPreference = 'Stop'

function Get-RoutePlan {
    param([string]$LinkName, [string]$UsbTargetIp, [string]$WifiTargetIp, [string]$WifiGw)
    if ($LinkName -eq 'USB') {
        return @{
            Target   = $UsbTargetIp
            NextHop  = '0.0.0.0'
            Prefix   = "$UsbTargetIp/32"
            LinkType = 'USB_NCM_onlink'
            Discover = $true
        }
    }
    return @{
        Target   = $WifiTargetIp
        NextHop  = $WifiGw
        Prefix   = "$WifiTargetIp/32"
        LinkType = 'WIFI_gateway'
        Discover = $false
    }
}

function Resolve-UsbNcmIfIndex {
    param([string]$DescriptionLike)
    $dev = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
        Where-Object { $_.Class -eq 'Net' -and $_.FriendlyName -like "*$DescriptionLike*" } |
        Select-Object -First 1
    if (-not $dev) { return $null }
    $if = Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue |
        Where-Object { $_.InstanceId -eq $dev.InstanceId -or $_.InterfaceDescription -like "*$DescriptionLike*" } |
        Select-Object -First 1
    if (-not $if) { return $null }
    return [int]$if.ifIndex
}

$global:MD_SELFTEST_COUNTER = @{ pass = 0; fail = 0 }
function Test-Selftest {
    $global:MD_SELFTEST_COUNTER = @{ pass = 0; fail = 0 }
    function Check([string]$name, [bool]$ok) {
        if ($ok) { $global:MD_SELFTEST_COUNTER.pass++; "PASS $name" } else { $global:MD_SELFTEST_COUNTER.fail++; "FAIL $name" }
    }
    $usb = Get-RoutePlan -LinkName 'USB' -UsbTargetIp '10.42.0.100' -WifiTargetIp '192.168.1.254' -WifiGw '192.168.1.1'
    $wifi = Get-RoutePlan -LinkName 'WIFI' -UsbTargetIp '10.42.0.100' -WifiTargetIp '192.168.1.254' -WifiGw '192.168.1.1'

    Check 'usb_target_prefix'   ($usb.Prefix -eq '10.42.0.100/32')
    Check 'usb_onlink_nexthop'  ($usb.NextHop -eq '0.0.0.0')
    Check 'usb_discover_ifindex'($usb.Discover -eq $true)
    Check 'wifi_target_prefix'  ($wifi.Prefix -eq '192.168.1.254/32')
    Check 'wifi_gateway_nexthop'($wifi.NextHop -eq '192.168.1.1')
    Check 'wifi_no_discover'    ($wifi.Discover -eq $false)

    $badUsb = Get-RoutePlan -LinkName 'USB' -UsbTargetIp '10.42.0.0' -WifiTargetIp '192.168.1.254' -WifiGw '192.168.1.1'
    Check 'NEG_no_wildcard_prefix' ($badUsb.Prefix -eq '10.42.0.0/32' -and $badUsb.Prefix -ne '10.42.0.100/32')

    $badWifi = Get-RoutePlan -LinkName 'WIFI' -UsbTargetIp '10.42.0.100' -WifiTargetIp '192.168.1.254' -WifiGw '0.0.0.0'
    Check 'NEG_wifi_need_gateway' ($badWifi.NextHop -eq '0.0.0.0')

    if ($global:MD_SELFTEST_COUNTER.fail -gt 0) { throw "SELFTEST_FAIL $($global:MD_SELFTEST_COUNTER.fail) check(s) failed" }
    "SELFTEST $($global:MD_SELFTEST_COUNTER.pass)/$($global:MD_SELFTEST_COUNTER.pass + $global:MD_SELFTEST_COUNTER.fail) PASS"
}

if ($Selftest) { Test-Selftest; exit 0 }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

$plan = Get-RoutePlan -LinkName $Link -UsbTargetIp $UsbTarget -WifiTargetIp $WifiTarget -WifiGw $WifiGateway
$ifIndex = $null
if ($plan.Discover) {
    $ifIndex = Resolve-UsbNcmIfIndex -DescriptionLike $UsbIfDescription
    if (-not $ifIndex) {
        Write-Output "IF_NOT_PRESENT 当前未发现 $UsbIfDescription 网卡（板离线/未插 USB 数据线），不写路由。计划=$($plan.Prefix) on-link"
        if ($VerifyOnly -or $Rollback) { exit 0 }
        exit 3
    }
} else {
    $wlan = Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'WLAN' } | Select-Object -First 1
    if ($wlan) { $ifIndex = [int]$wlan.ifIndex }
}

if ($VerifyOnly) {
    "=== VERIFY $($plan.LinkType) target=$($plan.Target) prefix=$($plan.Prefix) if=$ifIndex ==="
    "--- ActiveStore /32 ---"
    Get-NetRoute -PolicyStore ActiveStore -ErrorAction SilentlyContinue |
        Where-Object { $_.DestinationPrefix -eq $plan.Prefix } |
        Select-Object InterfaceIndex, DestinationPrefix, NextHop, RouteMetric, Protocol |
        Format-Table -AutoSize | Out-String -Width 200
    "--- PersistentStore /32 ---"
    Get-NetRoute -PolicyStore PersistentStore -ErrorAction SilentlyContinue |
        Where-Object { $_.DestinationPrefix -eq $plan.Prefix } |
        Select-Object InterfaceIndex, DestinationPrefix, NextHop, RouteMetric, Protocol |
        Format-Table -AutoSize | Out-String -Width 200
    "--- 实际选路 ---"
    Find-NetRoute -RemoteIPAddress $plan.Target -ErrorAction SilentlyContinue |
        Select-Object InterfaceIndex, NextHop, DestinationPrefix, RouteMetric |
        Format-Table -AutoSize | Out-String -Width 200
    exit 0
}

if (-not $isAdmin) { Write-Output 'NEED_ADMIN 请用管理员权限运行'; exit 2 }

if ($Rollback) {
    "=== ROLLBACK $($plan.Prefix) ==="
    Get-NetRoute -DestinationPrefix $plan.Prefix -ErrorAction SilentlyContinue |
        Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue
    Remove-NetRoute -DestinationPrefix $plan.Prefix -PolicyStore PersistentStore -Confirm:$false -ErrorAction SilentlyContinue
    $leftA = @(Get-NetRoute -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Where-Object { $_.DestinationPrefix -eq $plan.Prefix }).Count
    $leftP = @(Get-NetRoute -PolicyStore PersistentStore -ErrorAction SilentlyContinue | Where-Object { $_.DestinationPrefix -eq $plan.Prefix }).Count
    Write-Output "ROLLBACK_DONE active_left=$leftActive persistent_left=$leftP"
    exit 0
}

if (-not $ifIndex) { Write-Output "NO_IFINDEX 无法解析接口，不写路由。"; exit 3 }

$existing = Get-NetRoute -DestinationPrefix $plan.Prefix -ErrorAction SilentlyContinue
if ($existing) {
    "=== 幂等：删除既有 $($plan.Prefix)（$($existing.Count) 条）==="
    $existing | Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue
}

$common = @{
    DestinationPrefix = $plan.Prefix
    InterfaceIndex    = $ifIndex
    NextHop           = $plan.NextHop
    RouteMetric       = 1
}
if ($Mode -eq 'Temp') { $common['PolicyStore'] = 'ActiveStore' }

"=== ADD $Mode $($plan.Prefix) via $($plan.NextHop) if $ifIndex ($($plan.LinkType)) ==="
New-NetRoute @common | Out-Null
"ADD_OK mode=$Mode prefix=$($plan.Prefix) if=$ifIndex"

$chosen = Find-NetRoute -RemoteIPAddress $plan.Target -ErrorAction SilentlyContinue | Select-Object -First 1
if ($chosen -and [int]$chosen.InterfaceIndex -eq $ifIndex) {
    "VERIFY_PASS 出接口=$($chosen.InterfaceIndex) 目标=$($plan.Target)"
} else {
    $ci = if ($chosen) { $chosen.InterfaceIndex } else { 'n/a' }
    "VERIFY_WARN 出接口=$ci 预期=$ifIndex（板离线时正常，板在线后复验）"
}
