package org.suraksha.wear.ui

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import org.suraksha.wear.R

/**
 * The face of Suraksha on the wrist.
 *
 * A watch screen is glanced at, not read: the state has to be legible in the half second before the
 * wrist drops. So the centre is one large mark that changes shape and colour with what Suraksha is
 * doing — quiet, listening, speaking, or a fall — and the words underneath only confirm it.
 *
 * Every glyph is drawn here rather than shipped as an asset or an emoji, so it stays sharp at any
 * size and matches the colours exactly.
 */

object SurakshaColors {
    val Teal = Color(0xFF5EEAD4)
    val TealDim = Color(0xFF2DD4BF)
    val Amber = Color(0xFFFBBF24)
    val Green = Color(0xFF34D399)
    val Red = Color(0xFFF87171)
    val RedDeep = Color(0xFFDC2626)
    val Ink = Color(0xFFE6EDF7)
    val InkSoft = Color(0xFF9BB3D0)
    val InkFaint = Color(0xFF6B849E)
    val Surface = Color(0xFF13202F)
    val SurfaceAlarm = Color(0xFF2A1116)
}

enum class WatchMark { QUIET, LISTENING, SPEAKING, ALARM, MEASURING }

/**
 * The centrepiece: a ring that breathes while Suraksha is idle, fills while she is listening, and
 * pulses hard in red after a fall. [progress] is 0..1 and only used while listening.
 */
@Composable
fun SurakshaMark(
    mark: WatchMark,
    modifier: Modifier = Modifier,
    size: Int = 104,
) {
    val transition = rememberInfiniteTransition(label = "mark")
    val breathe by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(if (mark == WatchMark.ALARM) 900 else 2600, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "breathe",
    )
    val sweep by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(animation = tween(1400, easing = LinearEasing)),
        label = "sweep",
    )

    val accent = when (mark) {
        WatchMark.ALARM -> SurakshaColors.Red
        WatchMark.LISTENING -> SurakshaColors.Amber
        WatchMark.SPEAKING -> SurakshaColors.Teal
        WatchMark.MEASURING -> SurakshaColors.TealDim
        WatchMark.QUIET -> SurakshaColors.Teal
    }

    Box(modifier = modifier.size(size.dp), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.size(size.dp)) {
            val stroke = this.size.minDimension * 0.055f
            val inset = stroke / 2f + this.size.minDimension * 0.04f
            val arcSize = Size(this.size.width - inset * 2, this.size.height - inset * 2)
            val topLeft = Offset(inset, inset)

            // The halo: how alive the face looks without saying anything.
            drawCircle(
                color = accent.copy(alpha = 0.10f + 0.16f * breathe),
                radius = this.size.minDimension / 2f * (0.82f + 0.12f * breathe),
            )
            drawArc(
                color = accent.copy(alpha = 0.22f),
                startAngle = 0f,
                sweepAngle = 360f,
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = stroke, cap = StrokeCap.Round),
            )
            when (mark) {
                // A travelling arc while she is being listened to or measured: something is happening.
                WatchMark.LISTENING, WatchMark.MEASURING -> drawArc(
                    color = accent,
                    startAngle = sweep,
                    sweepAngle = 96f,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
                // A full ring that brightens, for speech and for the alarm.
                else -> drawArc(
                    color = accent.copy(alpha = 0.45f + 0.55f * breathe),
                    startAngle = -90f,
                    sweepAngle = 360f,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            }

            val glyph = this.size.minDimension * 0.42f
            translate(center.x - glyph / 2f, center.y - glyph / 2f) {
                when (mark) {
                    WatchMark.ALARM -> drawAlertGlyph(glyph, accent)
                    WatchMark.LISTENING -> drawListenGlyph(glyph, accent)
                    WatchMark.SPEAKING -> drawSpeechGlyph(glyph, accent, breathe)
                    WatchMark.MEASURING -> drawPulseLine(glyph, accent)
                    WatchMark.QUIET -> Unit  // the logo asset is drawn over the ring instead
                }
            }
        }
        if (mark == WatchMark.QUIET) {
            // The logo itself — the same vector the launcher icon and the website use — drawn over
            // the ring so the halo tints the glow and not the mark.
            Image(
                painter = painterResource(R.drawable.ic_suraksha_logo),
                contentDescription = "Suraksha",
                modifier = Modifier.size((size * 0.46f).dp),
            )
        }
    }
}

private inline fun DrawScope.translate(dx: Float, dy: Float, block: DrawScope.() -> Unit) {
    drawContext.transform.translate(dx, dy)
    block()
    drawContext.transform.translate(-dx, -dy)
}

/**
 * Suraksha's own mark, the same one the website wears: a shield with a heartbeat through it.
 * Coordinates are the brand SVG's 28x28 grid, scaled — so the watch and the web draw one logo.
 */
private fun DrawScope.drawShieldGlyph(s: Float, color: Color) {
    val k = s / 28f
    val shield = Path().apply {
        moveTo(14f * k, 2.5f * k)
        lineTo(24f * k, 6f * k)
        lineTo(24f * k, 13.6f * k)
        cubicTo(24f * k, 19.2f * k, 20f * k, 23.8f * k, 14f * k, 25.5f * k)
        cubicTo(8f * k, 23.8f * k, 4f * k, 19.2f * k, 4f * k, 13.6f * k)
        lineTo(4f * k, 6f * k)
        close()
    }
    drawPath(shield, color = color, style = Stroke(width = 1.9f * k, cap = StrokeCap.Round))
    drawPulseLine(s, color)
}

/** The heartbeat inside the shield, and the whole mark while her vitals are being measured. */
private fun DrawScope.drawPulseLine(s: Float, color: Color) {
    val k = s / 28f
    val beat = Path().apply {
        moveTo(9.2f * k, 14.1f * k)
        lineTo(11.5f * k, 14.1f * k)
        lineTo(12.9f * k, 10.9f * k)
        lineTo(14.9f * k, 16.9f * k)
        lineTo(16.4f * k, 14.1f * k)
        lineTo(18.8f * k, 14.1f * k)
    }
    drawPath(beat, color = color, style = Stroke(width = 2.1f * k, cap = StrokeCap.Round))
}

/** Sound arriving: three arcs, growing. Nothing to misread at twenty pixels. */
private fun DrawScope.drawListenGlyph(s: Float, color: Color) {
    val w = s * 0.1f
    listOf(0.32f, 0.58f, 0.84f).forEachIndexed { i, scale ->
        val d = s * scale
        drawArc(
            color = color.copy(alpha = 1f - 0.22f * i),
            startAngle = -55f,
            sweepAngle = 110f,
            useCenter = false,
            topLeft = Offset(s * 0.12f - d / 2f + s * 0.1f, s / 2f - d / 2f),
            size = Size(d, d),
            style = Stroke(width = w, cap = StrokeCap.Round),
        )
    }
    drawCircle(color = color, radius = s * 0.085f, center = Offset(s * 0.2f, s * 0.5f))
}

/** Three bars that rise and fall while Suraksha is talking. */
private fun DrawScope.drawSpeechGlyph(s: Float, color: Color, phase: Float) {
    val w = s * 0.13f
    val heights = floatArrayOf(0.45f + 0.4f * phase, 0.95f, 0.55f + 0.35f * (1f - phase))
    heights.forEachIndexed { i, h ->
        val x = s * (0.22f + 0.28f * i)
        val half = s * 0.44f * h
        drawLine(
            color = color,
            start = Offset(x, s * 0.5f - half),
            end = Offset(x, s * 0.5f + half),
            strokeWidth = w,
            cap = StrokeCap.Round,
        )
    }
}

private fun DrawScope.drawAlertGlyph(s: Float, color: Color) {
    val w = s * 0.13f
    drawLine(color, Offset(s * 0.5f, s * 0.08f), Offset(s * 0.5f, s * 0.62f), strokeWidth = w, cap = StrokeCap.Round)
    drawCircle(color = color, radius = s * 0.085f, center = Offset(s * 0.5f, s * 0.88f))
}

/** A small round action, used for the secondary controls either side of the main one. */
@Composable
fun MiniGlyph(kind: MiniKind, color: Color, size: Int = 20) {
    Canvas(modifier = Modifier.size(size.dp)) {
        val s = this.size.minDimension
        val w = s * 0.13f
        when (kind) {
            MiniKind.CHECK -> {
                drawLine(color, Offset(s * 0.18f, s * 0.54f), Offset(s * 0.42f, s * 0.78f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.42f, s * 0.78f), Offset(s * 0.84f, s * 0.24f), strokeWidth = w, cap = StrokeCap.Round)
            }
            MiniKind.FALL -> {
                drawLine(color, Offset(s * 0.5f, s * 0.14f), Offset(s * 0.5f, s * 0.6f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.3f, s * 0.42f), Offset(s * 0.5f, s * 0.62f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.7f, s * 0.42f), Offset(s * 0.5f, s * 0.62f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.22f, s * 0.84f), Offset(s * 0.78f, s * 0.84f), strokeWidth = w, cap = StrokeCap.Round)
            }
            MiniKind.READ -> {
                // Lines of text, the way a page reads from across a room.
                drawLine(color, Offset(s * 0.2f, s * 0.26f), Offset(s * 0.8f, s * 0.26f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.2f, s * 0.5f), Offset(s * 0.8f, s * 0.5f), strokeWidth = w, cap = StrokeCap.Round)
                drawLine(color, Offset(s * 0.2f, s * 0.74f), Offset(s * 0.56f, s * 0.74f), strokeWidth = w, cap = StrokeCap.Round)
            }
            MiniKind.SEND -> {
                val path = Path().apply {
                    moveTo(s * 0.16f, s * 0.5f)
                    lineTo(s * 0.86f, s * 0.18f)
                    lineTo(s * 0.62f, s * 0.86f)
                    lineTo(s * 0.5f, s * 0.58f)
                    close()
                }
                drawPath(path, color = color)
            }
        }
    }
}

enum class MiniKind { CHECK, FALL, SEND, READ }
