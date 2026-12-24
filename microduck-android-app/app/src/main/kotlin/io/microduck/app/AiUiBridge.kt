package io.microduck.app

import android.app.Activity
import android.graphics.Rect
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.ScrollView
import android.widget.TextView
import io.microduck.app.core.AiDebugPolicy
import java.lang.ref.WeakReference
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * debug AI 通道的 UI 桥：按控件名读屏/切页/点击/滚动，不走坐标，也不走 uiautomator。
 *
 * 为什么放 main 而不是 debug Receiver：Receiver 只在 debug 包；桥本身只操作本 App 已创建的
 * Activity，release 包没有任何组件能调用它。真正的入口仍是 debug-only 的 AiDebugReceiver。
 *
 * 一手：uiautomator 要等 UI idle；本 App 状态页姿态仪/ToF 会持续动画，本轮真机
 * `uiautomator dump` 报 `could not get idle state`。Google《BroadcastReceiver.goAsync()》
 * 仍受约 10 s 广播预算约束，所以 UI 等待上限用 [AiDebugPolicy.UI_WAIT_MS]。
 *
 * 安全：写板/运动类按钮拒绝点击。结果只是 COLLECTED 观测，不写 PASS。
 */
object AiUiBridge {

    data class Result(
        val ok: Boolean,
        val reason: String? = null,
        val next: String? = null,
        val fields: Map<String, Any?> = emptyMap(),
    )

    private val main = Handler(Looper.getMainLooper())
    @Volatile private var current: WeakReference<Activity>? = null

    fun attach(activity: Activity) {
        current = WeakReference(activity)
    }

    fun detach(activity: Activity) {
        if (current?.get() === activity) current = null
    }

    fun snapshot(): Result = onMain { dumpLocked(requireActivity()) }

    fun page(arg: String?): Result = onMain {
        val activity = requireActivity()
        if (activity !is MainActivity) {
            return@onMain Result(
                false,
                "NOT_ON_CONSOLE",
                "当前是 ${activity.javaClass.simpleName}；先 tap 退出遥控 回到控制台",
            )
        }
        val label = pageLabel(arg) ?: return@onMain Result(
            false,
            "PAGE_ARG_REQUIRED",
            "arg 用 状态/健康/设置/终端",
        )
        val tapped = tapLocked(activity, "标签页$label").let { hit ->
            if (hit.ok) hit else tapLocked(activity, label)
        }
        if (!tapped.ok) return@onMain tapped
        dumpLocked(activity).copy(fields = dumpLocked(activity).fields + ("requested_page" to label))
    }

    fun tap(arg: String?): Result = onMain {
        val name = arg?.trim().orEmpty()
        if (name.isEmpty()) {
            return@onMain Result(false, "TAP_ARG_REQUIRED", "arg 填 ui 回的 clicks 之一")
        }
        if (isDeniedTap(name)) {
            return@onMain Result(
                false,
                "TAP_DENIED",
                "该控件会写板、刷机、SSH 或让机器人动起来，AI 通道不点",
            )
        }
        tapLocked(requireActivity(), name)
    }

    fun scroll(arg: String?): Result = onMain {
        val activity = requireActivity()
        val dir = arg?.trim()?.lowercase().orEmpty().ifEmpty { "down" }
        if (dir != "down" && dir != "up") {
            return@onMain Result(false, "SCROLL_ARG_INVALID", "arg 用 down 或 up")
        }
        val scroller = findScrollView(activity.window.decorView)
            ?: return@onMain Result(false, "SCROLL_VIEW_MISSING", "当前页没有可滚区域")
        val direction = if (dir == "down") View.FOCUS_DOWN else View.FOCUS_UP
        scroller.fullScroll(direction)
        dumpLocked(activity).copy(fields = dumpLocked(activity).fields + ("scrolled" to dir))
    }

    private fun onMain(block: () -> Result): Result {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            return try {
                block()
            } catch (miss: UiMissing) {
                Result(false, miss.reason, miss.next)
            }
        }
        val latch = CountDownLatch(1)
        val box = AtomicReference<Result>()
        main.post {
            try {
                box.set(block())
            } catch (miss: UiMissing) {
                box.set(Result(false, miss.reason, miss.next))
            } catch (t: Throwable) {
                box.set(Result(false, "UI_EXCEPTION:${t.javaClass.simpleName}"))
            } finally {
                latch.countDown()
            }
        }
        return if (latch.await(AiDebugPolicy.UI_WAIT_MS, TimeUnit.MILLISECONDS)) {
            box.get() ?: Result(false, "UI_EMPTY")
        } else {
            Result(false, "UI_TIMEOUT", "主线程 ${AiDebugPolicy.UI_WAIT_MS} ms 内没完成")
        }
    }

    private fun requireActivity(): Activity {
        val activity = current?.get()
        if (activity == null || activity.isFinishing || activity.isDestroyed) {
            throw UiMissing("ACTIVITY_NOT_VISIBLE", "先启动 io.microduck.app/.MainActivity 并保持前台")
        }
        return activity
    }

    private fun dumpLocked(activity: Activity): Result {
        val clicks = linkedSetOf<String>()
        val texts = mutableListOf<String>()
        walk(activity.window.decorView, clicks, texts)
        val page = when (activity) {
            is MainActivity -> activity.aiCurrentPageLabel()
            is DriveActivity -> "遥控"
            else -> activity.javaClass.simpleName
        }
        return Result(
            true,
            fields = mapOf(
                "activity" to activity.javaClass.simpleName,
                "page" to page,
                "kind" to SessionHolder.kind,
                "session_state" to SessionHolder.sessionState(),
                "clicks" to clicks.take(40),
                "texts" to texts.take(36).map { clip(it, 72) },
                "note" to "COLLECTED_ONLY_NOT_PASS；缺席字段不当成 0",
            ),
        )
    }

    private fun tapLocked(activity: Activity, name: String): Result {
        val hits = mutableListOf<View>()
        findNamed(activity.window.decorView, name, hits)
        val target = hits.firstOrNull { it.isShown && it.isEnabled }
            ?: return Result(false, "TAP_NOT_FOUND", "先 cmd=ui 看 clicks；未找到 $name")
        val clicked = target.performClick()
        if (!clicked) {
            target.callOnClick()
        }
        return dumpLocked(activity).copy(
            fields = dumpLocked(activity).fields + mapOf(
                "tapped" to name,
                "click_handled" to clicked,
            ),
        )
    }

    private fun walk(view: View, clicks: MutableSet<String>, texts: MutableList<String>) {
        if (view.visibility != View.VISIBLE) return
        val onScreen = isOnScreen(view)
        val desc = view.contentDescription?.toString()?.trim().orEmpty()
        val text = (view as? TextView)?.text?.toString()?.trim().orEmpty()
        if (onScreen && view.isClickable) {
            // 可见文字优先：展开后按钮文案会变成「收起…」，contentDescription 可能仍是旧名。
            val label = text.ifEmpty { desc }
            if (label.isNotEmpty()) clicks += clip(label, 48)
        } else if (onScreen && text.length in 2..96 && texts.size < 48) {
            texts += text
        }
        if (view is ViewGroup) {
            for (i in 0 until view.childCount) walk(view.getChildAt(i), clicks, texts)
        }
    }

    private fun isOnScreen(view: View): Boolean {
        if (!view.isShown) return false
        val rect = Rect()
        return view.getGlobalVisibleRect(rect) && rect.width() > 0 && rect.height() > 0
    }

    private fun findNamed(view: View, name: String, hits: MutableList<View>) {
        if (view.visibility != View.VISIBLE) return
        val desc = view.contentDescription?.toString()?.trim().orEmpty()
        val text = (view as? TextView)?.text?.toString()?.trim().orEmpty()
        if (desc == name || text == name) hits += view
        if (view is ViewGroup) {
            for (i in 0 until view.childCount) findNamed(view.getChildAt(i), name, hits)
        }
    }

    private fun findScrollView(view: View): ScrollView? {
        if (view.visibility != View.VISIBLE) return null
        if (view is ScrollView) return view
        if (view is ViewGroup) {
            for (i in 0 until view.childCount) {
                findScrollView(view.getChildAt(i))?.let { return it }
            }
        }
        return null
    }

    private fun pageLabel(arg: String?): String? = when (arg?.trim()?.lowercase()) {
        "状态", "state", "0" -> "状态"
        "健康", "health", "1" -> "健康"
        "设置", "settings", "2" -> "设置"
        "终端", "ssh", "terminal", "3" -> "终端"
        else -> null
    }

    private fun isDeniedTap(name: String): Boolean = DENIED_TAPS.any { name == it || name.startsWith(it) }

    private fun clip(s: String, n: Int): String = if (s.length <= n) s else s.take(n) + "…"

    private class UiMissing(val reason: String, val next: String) : RuntimeException(reason)

    private val DENIED_TAPS = listOf(
        "一键休息",
        "恢复站立",
        "连接 Wi-Fi",
        "忘记 Wi-Fi 网络",
        "执行命令",
        "立即更新",
        "回滚",
        "下载并安装",
    )
}
