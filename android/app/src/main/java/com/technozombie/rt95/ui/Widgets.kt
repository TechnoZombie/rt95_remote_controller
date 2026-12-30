package com.technozombie.rt95.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

val Chassis = Color(0xFF141619)
val PanelColor = Color(0xFF202328)
val Bezel = Color(0xFF07080A)
val Edge = Color(0xFF3B414A)
val TextColor = Color(0xFFE8EAED)
val Muted = Color(0xFF8D959F)
val Accent = Color(0xFFFF9F1C)
val LedOn = Color(0xFF3DDC84)
val LedOff = Color(0xFFE5484D)

val KeyFace = Color(0xFF31363E)
val ActiveFace = Color(0xFFC96F00)
val ProgramFace = Color(0xFF4A3514)
private val DisabledFace = Color(0xFF272A30)
private val DisabledInk = Color(0xFF626973)

/** Rounded front-panel key, sinking when pressed like the desktop version. */
@Composable
fun PanelButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    fill: Color = KeyFace,
    ink: Color = TextColor,
    fontSize: TextUnit = 12.sp,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val shape = RoundedCornerShape(6.dp)
    val sink = if (pressed && enabled) 2.dp else 0.dp
    Box(
        modifier
            .clickable(interaction, indication = null, enabled, role = Role.Button, onClick = onClick)
    ) {
        Box(Modifier.matchParentSize().padding(top = 3.dp).background(Bezel, shape))
        Box(
            Modifier
                .matchParentSize()
                .padding(bottom = 3.dp)
                .offset(y = sink)
                .clip(shape)
                .background(if (enabled) fill else DisabledFace)
                .border(1.dp, Edge, shape)
        )
        Box(
            Modifier.fillMaxSize().align(Alignment.Center).padding(bottom = 3.dp).offset(y = sink),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text,
                color = if (enabled) ink else DisabledInk,
                fontSize = fontSize,
                lineHeight = fontSize,
                fontWeight = FontWeight.Bold,
                textAlign = TextAlign.Center,
                maxLines = 1,
                overflow = TextOverflow.Clip,
                modifier = Modifier.padding(horizontal = 4.dp),
            )
        }
    }
}

fun Modifier.panel(): Modifier = background(PanelColor).border(1.dp, Edge)

@Composable
fun Caption(
    text: String,
    modifier: Modifier = Modifier,
    color: Color = Muted,
    size: TextUnit = 11.sp,
    maxLines: Int = 1,
) {
    Text(
        text,
        modifier = modifier,
        color = color,
        fontSize = size,
        lineHeight = size * 1.3f,
        fontWeight = FontWeight.Bold,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
    )
}
