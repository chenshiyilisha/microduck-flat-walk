package io.microduck.app.core

/**
 * 板 LAN IPv4 可用性判定。
 *
 * 本板 front door 是 BLE；`robotd` 只听 unix socket。App TCP `:7788` 是 PC 侧
 * unix→TCP relay，**不是**板监听端口（`docs/active/microduck-主板到货-SSH只读实机验收与App适配-2026-11-14.md` §4.4）。
 * 因此 `net.status.ip4` 只能记下来给 UDP netpad `:4210` / 视频 mediad `:8443` 用，
 * 不得拼成 `ip:7788` 冒充板地址，也不得自动连接。
 *
 * `0.0.0.0` 是 BLE 广播「尚无 IPv4」的占位，不当成真地址。
 * 历史 `192.168.50.216` 是过期网段，本判定不把它当默认值。
 */
object BoardLanAddress {
    fun usable(ip: String?): String? {
        val s = ip?.trim().orEmpty()
        if (s.isEmpty() || s == "0.0.0.0") return null
        val parts = s.split('.')
        if (parts.size != 4) return null
        if (parts.any { p ->
                val n = p.toIntOrNull() ?: return@any true
                n !in 0..255 || (p.length > 1 && p.startsWith("0"))
            }
        ) return null
        return s
    }
}
