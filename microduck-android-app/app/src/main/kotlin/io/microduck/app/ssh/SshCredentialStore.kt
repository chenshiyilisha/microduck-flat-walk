package io.microduck.app.ssh

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys

/**
 * 主板 SSH 凭据安全存储。
 *
 * 项目铁律（2026-11-14《SSH 只读实机验收》）：凭据只在进程内存用一次即删，
 * 永不写文件 / 日志 / git。本类把「用户显式要保存的登录信息」存进
 * EncryptedSharedPreferences —— 底层由 Android Keystore 主密钥加密，落盘内容仍是密文，
 * 不违反「明文不落盘」原则（明文仅在内存中短暂存在）。
 *
 * 默认主机**刻意留空**（2026-12-18 真机纠错）：板 IP 不是固定值——历史上
 * `192.168.1.102` 经 ARP/MAC 证伪（MAC 38:d5:47… 非板），真 IP 随所连 Wi-Fi
 * DHCP 变化（如 `192.168.1.254`），还可能是 USB NCM 的 `10.42.0.100`。写死任何
 * 单一 IP 都会让首次连接必然失败且误导用户。真实 IP 走 [SshPanel.applyProvisionedIp]
 * 从 BLE `net.status` 回执回填；用户也可手填。空 host 在 UI/Repository 双层校验，
 * 不会误连（见 SshPanel.connect / SshRepository.connect）。
 *
 * 默认用户 radxa / 端口 22（板上 OpenSSH 实测），密码默认空（首次需输入）。
 */
object SshCredentialStore {

    private const val FILE = "microduck_ssh_creds"
    private const val K_HOST = "host"
    private const val K_PORT = "port"
    private const val K_USER = "user"
    private const val K_PASS = "password"

    /** 空 = 不预设假 IP；真值从 BLE net.status 回填或用户手填。见类注释 2026-12-18 纠错。 */
    private const val DEFAULT_HOST = ""
    private const val DEFAULT_PORT = 22
    private const val DEFAULT_USER = "radxa"

    private fun prefs(ctx: Context): SharedPreferences {
        // security-crypto 1.0.0：无 MasterKey 类，用 MasterKeys.getOrCreate 生成
        // AES256_GCM 主密钥文件，返回其路径（String），作为 create 的第 2 参。
        val masterKeyFile = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
        return EncryptedSharedPreferences.create(
            FILE,
            masterKeyFile,
            ctx,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    data class Creds(
        val host: String,
        val port: Int,
        val user: String,
        val password: String,
    )

    fun load(ctx: Context): Creds {
        val p = prefs(ctx)
        return Creds(
            host = p.getString(K_HOST, DEFAULT_HOST) ?: DEFAULT_HOST,
            port = (p.getString(K_PORT, null) ?: DEFAULT_PORT.toString()).toIntOrNull()
                ?: DEFAULT_PORT,
            user = p.getString(K_USER, DEFAULT_USER) ?: DEFAULT_USER,
            password = p.getString(K_PASS, "") ?: "",
        )
    }

    fun save(ctx: Context, creds: Creds) {
        prefs(ctx).edit().apply {
            putString(K_HOST, creds.host)
            putString(K_PORT, creds.port.toString())
            putString(K_USER, creds.user)
            putString(K_PASS, creds.password)
            apply()
        }
    }
}
