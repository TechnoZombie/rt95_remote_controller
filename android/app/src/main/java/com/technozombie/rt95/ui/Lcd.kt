package com.technozombie.rt95.ui

import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import com.technozombie.rt95.VfoState
import java.util.Locale
import kotlin.math.max
import kotlin.math.min

data class Palette(val background: Color, val ink: Color, val ghost: Color)

/** Each theme is (connected, disconnected), as on the desktop. */
val LcdThemes: Map<String, Pair<Palette, Palette>> = linkedMapOf(
    "Amber" to (palette(0xF5A83A, 0x1D1304, 0xE79C33) to palette(0x4B3D26, 0x1F190D, 0x453822)),
    "White" to (palette(0xF2F4F5, 0x14181C, 0xE1E5E8) to palette(0xA9AEB3, 0x4A5056, 0xA0A5AA)),
    "Dark" to (palette(0x1C1F23, 0xE8EDF2, 0x292D33) to palette(0x1C1F23, 0x656C75, 0x24282D)),
)

private fun palette(background: Long, ink: Long, ghost: Long) = Palette(
    Color(0xFF000000 or background), Color(0xFF000000 or ink), Color(0xFF000000 or ghost)
)

const val SCREEN_WIDTH = 320f
const val SCREEN_HEIGHT = 268f

/** One side of the dual-band LCD, drawn in the desktop canvas coordinates and scaled. */
@Composable
fun VfoScreen(
    side: String,
    state: VfoState,
    selected: Boolean,
    palette: Palette,
    modifier: Modifier = Modifier,
) {
    val frequency = state.details?.frequencyHz?.let { "${it / 1_000_000.0} megahertz" }
    Canvas(
        modifier
            .background(palette.background)
            .clipToBounds()
            .semantics {
                contentDescription = "VFO $side ${state.channel} ${frequency ?: state.message}"
            }
    ) {
        val scale = min(size.width / SCREEN_WIDTH, size.height / SCREEN_HEIGHT)
        drawIntoCanvas {
            val canvas = it.nativeCanvas
            canvas.save()
            canvas.scale(scale, scale)
            LcdPainter(canvas, palette).draw(size.width / scale, side, state, selected)
            canvas.restore()
        }
    }
}

private val SEGMENTS = mapOf(
    '0' to "abcdef", '1' to "bc", '2' to "abged", '3' to "abgcd", '4' to "fgbc",
    '5' to "afgcd", '6' to "afgedc", '7' to "abc", '8' to "abcdefg", '9' to "abfgcd",
    '-' to "g",
)

private class LcdPainter(private val canvas: Canvas, private val palette: Palette) {
    private val ink = palette.ink.toArgb()
    private val ghost = palette.ghost.toArgb()
    private val background = palette.background.toArgb()
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    }

    fun draw(width: Float, side: String, state: VfoState, selected: Boolean) {
        badge(12f, 12f, side, true, 13f)
        badge(48f, 14f, "MAIN", selected)
        badge(width - 68, 14f, if (state.cos == "Unavailable") "BUSY ?" else "BUSY", state.cos == "ACTIVE")

        // A lone screen (dual watch off) has room for a larger, centred readout.
        val wide = width > 500
        textCentred(12f, 58f, state.channel, if (wide) 20f else 17f)

        val details = state.details
        var frequency = "---.---"
        var fine = "--"
        details?.frequencyHz?.let { hz ->
            frequency = String.format(Locale.ROOT, "%d.%03d", hz / 1_000_000, hz % 1_000_000 / 1000)
            fine = String.format(Locale.ROOT, "%02d", hz % 1000 / 10)
        }
        val digitWidth = if (wide) 44f else 29f
        val digitHeight = if (wide) 84f else 58f
        val fineWidth = if (wide) 26f else 17f
        val fineHeight = if (wide) 50f else 34f
        val unitSize = if (wide) 12f else 9f
        canvas.save()
        if (wide) {
            val readout = digitsAdvance(frequency, digitWidth, digitHeight) + 2 +
                digitsAdvance(fine, fineWidth, fineHeight) + measure("MHz", unitSize)
            canvas.translate((width - readout) / 2 - 14, 0f)
        }
        var x = digits(frequency, 14f, 82f, digitWidth, digitHeight)
        x = digits(fine, x + 2, 82 + digitHeight - fineHeight, fineWidth, fineHeight)
        textCentred(x, 89f, "MHz", unitSize)
        canvas.restore()

        if (details == null) {
            wrapped(12f, if (wide) 190f else 170f, state.message, 10f, width - 24)
            return
        }

        val shift = mapOf("Simplex" to "SIMPLEX", "+" to "DUP +", "-" to "DUP −", "Split" to "SPLIT")
        val tagsY = if (wide) 174f else 156f
        val power = if (details.power == "Medium") "MID" else details.power.uppercase(Locale.ROOT)
        var tagX = 12f
        for (label in listOf(details.bandwidth, "PWR $power", shift[details.duplex] ?: details.duplex)) {
            tagX = badge(tagX, tagsY, label, true) + 8
        }
        if (details.txDisabled) badge(tagX, tagsY, "TX OFF", true)

        val offset = details.offsetHz?.let { String.format(Locale.ROOT, "%.6f MHz", it / 1_000_000.0) }
        val rows = listOf(
            "OFFSET" to (offset ?: "Unavailable"),
            "RX TONE" to details.rxTone,
            "TX TONE" to details.txTone,
        )
        if (wide) {
            val column = (width - 24) / rows.size
            rows.forEachIndexed { index, (caption, value) ->
                val left = 12 + index * column
                wrapped(left, 204f, caption, 8f, column)
                wrapped(left, 219f, value, 10f, column - 10)
            }
            return
        }
        var y = 190f
        for ((caption, value) in rows) {
            wrapped(12f, y, caption, 8f, 70f)
            val bottom = wrapped(84f, y - 2, value, 10f, width - 94)
            y = max(y + 24, bottom + 6)
        }
    }

    /** Sizes are desktop points; canvas units are pixels at 96 dpi. */
    private fun prepare(size: Float, colour: Int = ink) {
        paint.textSize = size * 4 / 3
        paint.color = colour
    }

    private fun measure(text: String, size: Float): Float {
        prepare(size)
        return paint.measureText(text)
    }

    private fun textCentred(x: Float, y: Float, text: String, size: Float) {
        prepare(size)
        canvas.drawText(text, x, y - (paint.ascent() + paint.descent()) / 2, paint)
    }

    /** Draws word-wrapped text from its top edge and returns the bottom edge. */
    private fun wrapped(x: Float, y: Float, text: String, size: Float, width: Float): Float {
        prepare(size)
        var top = y
        var line = ""
        fun emit() {
            canvas.drawText(line, x, top - paint.ascent(), paint)
            top += paint.fontSpacing
        }
        for (word in text.split(' ')) {
            val candidate = if (line.isEmpty()) word else "$line $word"
            if (line.isNotEmpty() && paint.measureText(candidate) > width) {
                emit()
                line = word
            } else {
                line = candidate
            }
        }
        emit()
        return top
    }

    private fun box(left: Float, top: Float, right: Float, bottom: Float, colour: Int) {
        paint.color = colour
        canvas.drawRect(left, top, right, bottom, paint)
    }

    private fun badge(x: Float, y: Float, label: String, active: Boolean, size: Float = 9f): Float {
        val textWidth = measure(label, size)
        val right = x + textWidth + 12
        val bottom = y + paint.fontSpacing + 4
        box(x, y, right, bottom, if (active) ink else ghost)
        if (!active) box(x + 1, y + 1, right - 1, bottom - 1, background)
        paint.color = if (active) background else ghost
        canvas.drawText(label, x + 6, y + 2 - paint.ascent(), paint)
        return right
    }

    private fun thickness(height: Float) = max(2, height.toInt() / 9).toFloat()

    private fun digitsAdvance(text: String, width: Float, height: Float): Float {
        val thick = thickness(height)
        return text.fold(0f) { total, char -> total + if (char == '.') thick * 2.4f else width + thick }
    }

    /** Draws seven-segment digits and returns the x position after the last one. */
    private fun digits(text: String, start: Float, y: Float, width: Float, height: Float): Float {
        val thick = thickness(height)
        val half = height / 2
        var x = start
        for (char in text) {
            if (char == '.') {
                box(x, y + height - thick, x + thick, y + height, ink)
                x += thick * 2.4f
                continue
            }
            val lit = SEGMENTS[char].orEmpty()
            fun colour(segment: Char) = if (segment in lit) ink else ghost
            box(x + 1, y, x + width - 1, y + thick, colour('a'))
            box(x + width - thick, y + 1, x + width, y + half - 1, colour('b'))
            box(x + width - thick, y + half + 1, x + width, y + height - 1, colour('c'))
            box(x + 1, y + height - thick, x + width - 1, y + height, colour('d'))
            box(x, y + half + 1, x + thick, y + height - 1, colour('e'))
            box(x, y + 1, x + thick, y + half - 1, colour('f'))
            box(x + 1, y + half - thick / 2, x + width - 1, y + half + thick / 2, colour('g'))
            x += width + thick
        }
        return x
    }
}
