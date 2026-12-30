package com.technozombie.rt95.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.technozombie.rt95.RadioState
import com.technozombie.rt95.RadioViewModel
import com.technozombie.rt95.ServerSettings

private val Gap = 6.dp

@Composable
fun RadioApp(model: RadioViewModel) {
    MaterialTheme(colorScheme = darkColorScheme(primary = Accent, surface = PanelColor)) {
        var editing by rememberSaveable { mutableStateOf(model.settings.baseUrl() == null) }
        BoxWithConstraints(Modifier.fillMaxSize().background(Chassis).safeDrawingPadding().padding(Gap)) {
            val editServer = { editing = true }
            if (maxWidth > maxHeight && maxWidth >= 640.dp) {
                LandscapeLayout(model, editServer, tall = maxHeight >= 560.dp)
            } else {
                PortraitLayout(model, editServer, stackScreens = maxWidth < 600.dp)
            }
        }
        if (editing) {
            ServerDialog(
                model.settings,
                onDismiss = { editing = false },
                onSave = {
                    model.saveSettings(it)
                    editing = false
                },
            )
        }
    }
}

@Composable
private fun LandscapeLayout(model: RadioViewModel, editServer: () -> Unit, tall: Boolean) {
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(Gap)) {
        if (tall) {
            Header(model)
            Row(Modifier.fillMaxWidth().panel().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                ServerButton(model, editServer)
                Spacer(Modifier.width(12.dp))
                PortSelector(model, Modifier.weight(1f))
                ConnectionButtons(model)
            }
        } else {
            Row(Modifier.fillMaxWidth().panel().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                Led(model)
                Brand(16)
                Spacer(Modifier.width(8.dp))
                ServerButton(model, editServer)
                PortSelector(model, Modifier.weight(1f))
                ConnectionButtons(model)
            }
        }
        Row(Modifier.weight(1f).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Gap)) {
            Faceplate(model, Modifier.weight(1f).fillMaxHeight())
            MemoryPanel(model, Modifier.width(if (tall) 260.dp else 186.dp).fillMaxHeight())
            Microphone(model, Modifier.width(if (tall) 280.dp else 208.dp).fillMaxHeight())
        }
        Activity(model)
    }
}

@Composable
private fun PortraitLayout(model: RadioViewModel, editServer: () -> Unit, stackScreens: Boolean) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(Gap),
    ) {
        Header(model)
        Column(Modifier.fillMaxWidth().panel().padding(8.dp)) {
            ServerButton(model, editServer, Modifier.fillMaxWidth())
            PortSelector(model, Modifier.fillMaxWidth())
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                ConnectionButtons(model)
            }
        }
        Column(Modifier.fillMaxWidth().panel().padding(8.dp)) {
            Lcd(model, Modifier.fillMaxWidth(), stacked = stackScreens, fixedHeight = true)
            Controls(model)
        }
        MemoryPanel(model, Modifier.fillMaxWidth().height(320.dp))
        Microphone(model, Modifier.fillMaxWidth().height(350.dp))
        Activity(model)
    }
}

@Composable
private fun Brand(size: Int) {
    Row {
        Text("RETEVIS", color = TextColor, fontSize = size.sp, fontWeight = FontWeight.Bold)
        Text(" RT-95", color = Accent, fontSize = size.sp, fontWeight = FontWeight.Bold)
    }
}

private fun online(model: RadioViewModel) = model.serverError == null && model.radio.connected

private fun connectionText(model: RadioViewModel) = when {
    model.serverError != null -> "Server offline"
    else -> model.radio.connectionText
}

@Composable
private fun Led(model: RadioViewModel) {
    Box(
        Modifier
            .padding(horizontal = 8.dp)
            .size(11.dp)
            .background(if (online(model)) LedOn else LedOff, CircleShape)
    )
}

@Composable
private fun Header(model: RadioViewModel) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Brand(20)
            Caption("DUAL BAND  •  REMOTE CONTROL", size = 9.sp)
        }
        Led(model)
        Caption(connectionText(model), Modifier.widthIn(max = 220.dp), TextColor, 12.sp, maxLines = 2)
    }
}

@Composable
private fun ServerButton(model: RadioViewModel, onClick: () -> Unit, modifier: Modifier = Modifier) {
    val host = model.settings.host
    PanelButton(
        if (host.isBlank()) "SET SERVER" else "$host:${model.settings.port}",
        onClick,
        modifier.widthIn(min = 96.dp, max = 180.dp).height(38.dp),
        fontSize = 11.sp,
    )
}

@Composable
private fun PortSelector(model: RadioViewModel, modifier: Modifier) {
    var open by remember { mutableStateOf(false) }
    val enabled = model.serverError == null && model.radio.link == "disconnected"
    Row(modifier.padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) {
            val label = if (model.radio.link == "disconnected") {
                model.selectedPort?.label ?: "No serial port"
            } else {
                model.radio.port.orEmpty()
            }
            Caption(
                "$label  ▾",
                Modifier
                    .fillMaxWidth()
                    .background(Bezel)
                    .clickable(enabled) { open = true }
                    .padding(horizontal = 8.dp, vertical = 11.dp),
                if (enabled) TextColor else Muted,
            )
            DropdownMenu(open, onDismissRequest = { open = false }) {
                model.ports.forEach { port ->
                    DropdownMenuItem(
                        text = { Text(port.label) },
                        onClick = {
                            model.selectedPort = port
                            open = false
                        },
                    )
                }
            }
        }
        PanelButton(
            "⟳",
            model::refreshPorts,
            Modifier.padding(start = 4.dp).size(width = 42.dp, height = 38.dp),
            enabled = model.serverError == null,
            fontSize = 18.sp,
        )
    }
}

@Composable
private fun ConnectionButtons(model: RadioViewModel) {
    val reachable = model.serverError == null
    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        PanelButton(
            "CONNECT",
            model::connect,
            Modifier.size(width = 90.dp, height = 38.dp),
            enabled = reachable && model.radio.link == "disconnected" && model.selectedPort != null,
            fill = ActiveFace,
            fontSize = 11.sp,
        )
        PanelButton(
            "DISCONNECT",
            model::disconnect,
            Modifier.size(width = 104.dp, height = 38.dp),
            enabled = reachable && model.radio.connected,
            fontSize = 11.sp,
        )
    }
}

@Composable
private fun Lcd(model: RadioViewModel, modifier: Modifier, stacked: Boolean, fixedHeight: Boolean) {
    val radio = model.radio
    val themes = LcdThemes[model.theme] ?: LcdThemes.getValue("Amber")
    val palette = if (online(model)) themes.first else themes.second

    // Like the radio, show only the selected VFO when dual watch is off.
    val lastSingle = remember { mutableStateOf<String?>(null) }
    val single = when {
        radio.dualWatch -> null
        radio.vfo == "A" || radio.vfo == "B" -> radio.vfo
        radio.vfo == "Unavailable" -> lastSingle.value
        else -> null
    }
    lastSingle.value = single

    Column(modifier.background(Bezel).padding(6.dp)) {
        val screens = listOf("A" to radio.screenA, "B" to radio.screenB)
            .filter { single == null || it.first == single }
        val screen: @Composable (Int, Modifier) -> Unit = { index, screenModifier ->
            val (side, state) = screens[index]
            VfoScreen(side, state, radio.vfo == side, palette, screenModifier)
        }
        val ratio = SCREEN_WIDTH / SCREEN_HEIGHT
        if (stacked) {
            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                screens.indices.forEach { screen(it, Modifier.fillMaxWidth().aspectRatio(ratio)) }
            }
        } else {
            val rowModifier = if (fixedHeight) {
                Modifier.fillMaxWidth().aspectRatio(ratio * 2)
            } else {
                Modifier.fillMaxWidth().weight(1f)
            }
            Row(rowModifier, horizontalArrangement = Arrangement.spacedBy(3.dp)) {
                screens.indices.forEach { screen(it, Modifier.weight(1f).fillMaxHeight()) }
            }
        }
        Column(
            Modifier.fillMaxWidth().padding(top = 3.dp).background(palette.background)
                .padding(horizontal = 8.dp, vertical = 3.dp)
        ) {
            Caption(radio.settingsText, color = palette.ink, size = 10.sp, maxLines = 2)
            Caption(radio.identityText, color = palette.ink, size = 10.sp)
        }
    }
}

@Composable
private fun Controls(model: RadioViewModel) {
    val radio = model.radio
    val connected = online(model)
    val canStep = connected && !radio.memoryBusy && radio.memories.size > 1
    Row(Modifier.fillMaxWidth().padding(top = Gap), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        val key = Modifier.weight(1f).height(44.dp)
        PanelButton("▼ MEM.DOWN", { model.stepMemory(-1) }, key, canStep, fontSize = 11.sp)
        PanelButton("▲ MEM.UP", { model.stepMemory(1) }, key, canStep, fontSize = 11.sp)
        PanelButton("STATUS", model::requestStatus, key, connected, fontSize = 11.sp)
    }
    Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Caption(radio.memoryScanText, Modifier.weight(1f), size = 10.sp, maxLines = 2)
        LcdThemes.keys.forEach { theme ->
            PanelButton(
                theme.uppercase(),
                { model.selectTheme(theme) },
                Modifier.padding(start = 2.dp).size(width = 54.dp, height = 30.dp),
                fill = if (theme == model.theme) ActiveFace else KeyFace,
                fontSize = 9.sp,
            )
        }
    }
}

@Composable
private fun Faceplate(model: RadioViewModel, modifier: Modifier) {
    Column(modifier.panel().padding(6.dp)) {
        Lcd(model, Modifier.weight(1f).fillMaxWidth(), stacked = false, fixedHeight = false)
        Controls(model)
    }
}

@Composable
private fun MemoryPanel(model: RadioViewModel, modifier: Modifier) {
    val radio = model.radio
    val enabled = online(model) && !radio.memoryBusy
    val grid = rememberLazyGridState()
    LaunchedEffect(radio.activeMemory, radio.memories.size) {
        val index = radio.memories.indexOfFirst { it.channel == radio.activeMemory }
        val visible = grid.layoutInfo.visibleItemsInfo.any { it.index == index }
        if (index >= 0 && !visible) grid.animateScrollToItem(index)
    }
    Column(modifier.panel().padding(6.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Caption("MEMORY LIST", Modifier.padding(bottom = 6.dp))
        if (radio.memories.isEmpty()) {
            Caption("Connect to load channels")
        }
        LazyVerticalGrid(
            columns = GridCells.Fixed(3),
            state = grid,
            modifier = Modifier.fillMaxSize(),
            horizontalArrangement = Arrangement.spacedBy(3.dp),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            items(radio.memories, key = { it.channel }) { memory ->
                PanelButton(
                    memory.caption,
                    { model.selectMemory(memory.channel) },
                    Modifier.fillMaxWidth().height(40.dp),
                    enabled = enabled,
                    fill = if (memory.channel == radio.activeMemory) ActiveFace else KeyFace,
                    fontSize = 10.sp,
                )
            }
        }
    }
}

@Composable
private fun Microphone(model: RadioViewModel, modifier: Modifier) {
    val enabled = online(model)
    BoxWithConstraints(modifier.panel().padding(6.dp)) {
        val showGrille = maxHeight >= 340.dp
        // Four key rows plus A/B share the height that the title and grille leave.
        val keyHeight: Dp = ((maxHeight - if (showGrille) 70.dp else 20.dp) / 5 - 4.dp).coerceIn(30.dp, 56.dp)
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Caption("DTMF MICROPHONE")
            if (showGrille) Grille()
            val programmable = listOf("PA", "PB", "PC", "PD")
            listOf("123", "456", "789", "*0#").forEachIndexed { row, keys ->
                KeyRow(keyHeight) {
                    keys.forEach { key ->
                        PanelButton(
                            key.toString(),
                            { model.sendKey(key.toString()) },
                            Modifier.weight(1f).fillMaxHeight(),
                            enabled,
                            fontSize = 17.sp,
                        )
                    }
                    PanelButton(
                        programmable[row],
                        { model.sendKey(programmable[row]) },
                        Modifier.weight(1f).padding(start = 8.dp).fillMaxHeight(),
                        enabled,
                        fill = ProgramFace,
                        ink = Accent,
                    )
                }
            }
            KeyRow(keyHeight) {
                PanelButton("A/B", model::toggleVfo, Modifier.weight(3f).fillMaxHeight(), enabled)
                Spacer(Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun KeyRow(height: Dp, content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) {
    Row(
        Modifier.widthIn(max = 300.dp).fillMaxWidth().height(height),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        content = content,
    )
}

@Composable
private fun ColumnScope.Grille() {
    repeat(4) {
        Box(Modifier.width(120.dp).height(3.dp).background(Bezel, CircleShape))
    }
}

@Composable
private fun Activity(model: RadioViewModel) {
    val radio = model.radio
    val error = model.commandError ?: model.serverError
    Column(Modifier.fillMaxWidth().panel().padding(horizontal = 8.dp, vertical = 3.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Caption(radio.lastCommand, Modifier.weight(1f), TextColor)
            Caption(radio.lastResult, size = 10.sp)
        }
        Caption(error ?: radio.activity, color = if (error == null) Muted else LedOff, maxLines = 2)
    }
}

@Composable
private fun ServerDialog(current: ServerSettings, onDismiss: () -> Unit, onSave: (ServerSettings) -> Unit) {
    var host by rememberSaveable { mutableStateOf(current.host) }
    var port by rememberSaveable { mutableStateOf(current.port.toString()) }
    var token by remember { mutableStateOf(current.token) }
    var showToken by remember { mutableStateOf(false) }
    val candidate = ServerSettings(host.trim(), port.toIntOrNull() ?: 0, token.trim())
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Server") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                OutlinedTextField(
                    host,
                    { host = it },
                    label = { Text("IP address or host name") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                )
                OutlinedTextField(
                    port,
                    { port = it },
                    label = { Text("Port") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
                OutlinedTextField(
                    token,
                    { token = it },
                    label = { Text("Access token") },
                    singleLine = true,
                    visualTransformation = if (showToken) VisualTransformation.None else PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                )
                TextButton({ showToken = !showToken }) { Text(if (showToken) "Hide token" else "Show token") }
            }
        },
        confirmButton = {
            TextButton({ onSave(candidate) }, enabled = candidate.baseUrl() != null) { Text("Save") }
        },
        dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
    )
}
