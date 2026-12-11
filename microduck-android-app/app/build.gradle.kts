import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

/**
 * 固定签名：所有对外发布的 APK 必须用同一证书（Google《为应用签名》——
 * 不同证书签名的新版本无法覆盖安装）。密钥与密码只从本机 local.properties 读取，
 * 该文件已被 .gitignore 忽略，绝不入库；缺配置时回退 AGP 默认 debug 证书，
 * 并由 tools/publish_release.py 的证书指纹门禁拒绝发布（不静默放行）。
 */
val localProperties = Properties().apply {
    val f = rootProject.file("local.properties")
    if (f.isFile) f.inputStream().use { load(it) }
}
val fixedKeystore = localProperties.getProperty("microduck.keystore")?.let { file(it) }
val fixedSigningReady = fixedKeystore?.isFile == true &&
    listOf("microduck.storePassword", "microduck.keyAlias", "microduck.keyPassword")
        .all { !localProperties.getProperty(it).isNullOrBlank() }
if (!fixedSigningReady) {
    println("WARN: 未配置 microduck.* 固定签名，本包用 AGP 默认 debug 证书；publish_release.py 会拒发")
}

// Kotlin 2.4.0：kotlinOptions DSL 已废弃（jvmTarget: String 直接报 error，非 warning），
// 必须用顶层 compilerOptions DSL。K2 + Kotlin Gradle Plugin 2.4 的正确写法。
kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

android {
    namespace = "io.microduck.app"
    // 本机装了 android-35 / android-36.1（见 C:/Users/hejih/AppData/Local/Android/Sdk/platforms）
    compileSdk = 35

    defaultConfig {
        applicationId = "io.microduck.app"
        minSdk = 26        // BLE 需 Android 8+（BluetoothGatt 稳定）
        targetSdk = 35
        versionCode = 4
        versionName = "0.3.1"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    // 两条构建类型共用同一个固定证书：debug 包就是可发布的包，避免「测试机装 debug、
    // 发布用 release」两套证书导致覆盖安装失败。缺配置时不创建该 signingConfig。
    val fixedConfig = if (fixedSigningReady) {
        signingConfigs.create("fixed") {
            storeFile = fixedKeystore
            storePassword = localProperties.getProperty("microduck.storePassword")
            keyAlias = localProperties.getProperty("microduck.keyAlias")
            keyPassword = localProperties.getProperty("microduck.keyPassword")
            enableV1Signing = true
            enableV2Signing = true
        }
    } else null

    buildTypes {
        getByName("debug") { if (fixedConfig != null) signingConfig = fixedConfig }
        getByName("release") {
            if (fixedConfig != null) signingConfig = fixedConfig
            // R8 代码缩减 + 资源缩减（Google 官方《Enable app optimization with R8》建议发布构建开启）。
            // 依据：developer.android.com keep-rule-examples / full-mode。
            // 项目 Gson 仅序列化 Map/JsonObject（无 typed 数据类反射，见 proguard-rules.pro 注释），
            // 故只需 Gson 通用 keep 规则，无需给业务类加包范围 keep。
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
}

dependencies {
    implementation(project(":core"))
    implementation("com.google.code.gson:gson:2.10.1")
    // P1+ 美化：Material Components（Views 体系），不用 Compose 重写整个 UI。
    // 用 MaterialCardView / MaterialButton，Activity 改 AppCompatActivity + M3 深色主题。
    implementation("com.google.android.material:material:1.12.0")
    // 显式声明而非依赖 material 的传递：MainActivity 直接用 AppCompatActivity /
    // ViewCompat / WindowInsetsCompat，传递依赖版本由 material 的 POM 决定会随升级漂移。
    implementation("androidx.appcompat:appcompat:1.6.1")
    // 主板 SSH 通道：mwiede JSch 分支（原版 0.1.55 仅支持已废弃的 DH-sha1 KEX，连不上
    // 现代 OpenSSH；此分支补了 group14-sha256 / group-exchange-sha256 / curve25519）。
    // 一手核验：aliyun central + mavenCentral 均 200（com.github.mwiede:jsch:0.2.19）。
    implementation("com.github.mwiede:jsch:0.2.19")
    // SSH 凭据安全存储：EncryptedSharedPreferences 底层用 Android Keystore 主密钥，
    // 绝不落明文（项目铁律：凭据不写文件/日志/git）。1.0.0 在 aliyun google 源 200。
    implementation("androidx.security:security-crypto:1.0.0")
    // ViewCompat / WindowInsetsCompat 由 material + appcompat 传递依赖提供（Maven POM
    // compile scope ⇒ 对 compileClasspath 可见）。⚠️ 别显式写 androidx.core:core:1.13.1：
    // 新坐标会强制 Gradle 去 dl.google.com 校验元数据，国内超时导致整包构建失败；
    // 而缓存里虽已有该版本产物，Gradle 仍会先做仓库 HEAD 检查。

    // ── 阶段 2 ViewModel + UDF ──
    // 官方架构组件（developer.android.com/topic/libraries/architecture/viewmodel 一手核验）：
    // ViewModel 手动工厂构造（不引入 Hilt），UI 用 lifecycleScope.launch { repeatOnLifecycle(STARTED)
    // { viewModel.uiState.collect { … } } } 渲染。activity-ktx 提供 by viewModels 委托，
    // lifecycle-runtime-ktx 提供 repeatOnLifecycle，lifecycle-viewmodel-ktx 提供 viewModelScope。
    // 协程用 kotlinx-coroutines-android（ViewModel 内 collect 需 Main 调度器）。
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.activity:activity-ktx:1.8.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")

    // ── 配对码扫码（2026-11-21）──
    // 一手依据：developer.android.com/media/camera/camerax/mlkitanalyzer 推荐
    // CameraController + MlKitAnalyzer + BarcodeScanner；developers.google.com/ml-kit/
    // vision/barcode-scanning/android 的 bundled 模型在构建时静态链接、无需 Google Play
    // services（国内机型可用），代价是包体 +约 2.4 MB。四源 HEAD 实测阿里云 google 镜像
    // camera-* 1.4.2 / barcode-scanning 17.3.0 均 200；dl.google.com 在本机超时，故沿用镜像。
    val cameraxVersion = "1.4.2"
    implementation("androidx.camera:camera-core:$cameraxVersion")
    implementation("androidx.camera:camera-camera2:$cameraxVersion")
    implementation("androidx.camera:camera-lifecycle:$cameraxVersion")
    implementation("androidx.camera:camera-view:$cameraxVersion")
    implementation("androidx.camera:camera-mlkit-vision:$cameraxVersion")
    implementation("com.google.mlkit:barcode-scanning:17.3.0")

    // ── WebRTC 只读视频（2026-12-03）──
    // 一手核验：Maven Central metadata 与阿里云镜像 POM 均 200
    //   io.github.webrtc-sdk:android:150.7871.09（仓库 README 明写该坐标）
    //   com.squareup.okhttp3:okhttp:4.12.0（WebSocket 信令客户端；OkHttp 官方 WS API）
    // 安全边界见 core/WebRtcSignalling.kt：只接视频 consumer，数据通道不发任何 RPC。
    implementation("io.github.webrtc-sdk:android:150.7871.09")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
