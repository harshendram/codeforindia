package org.suraksha.wear.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import org.suraksha.wear.suraksha.SurakshaState

/**
 * Amma's watch face for Suraksha.
 *
 * She glances at this, she does not study it. One mark in the middle carries the state — quiet,
 * listening, speaking, or a fall — and everything else is secondary: a line of words, one large
 * action, and two small ones. On a fall the whole face turns red so it reads from arm's length.
 */
@Composable
fun SurakshaWatchScreen(
    state: SurakshaState,
    onCheckIn: () -> Unit,
    onSendNow: () -> Unit,
    onImOkay: () -> Unit,
    onSimulateFall: () -> Unit,
) {
    var reading by remember { mutableStateOf(false) }
    val alarm = state.fallAlert
    // Suraksha is waiting for her answer right now, on the watch.
    val listening = state.surakshaLive && state.recording

    val mark = when {
        alarm -> WatchMark.ALARM
        state.recording -> WatchMark.LISTENING
        state.surakshaLive -> WatchMark.SPEAKING
        state.measuringVitals -> WatchMark.MEASURING
        else -> WatchMark.QUIET
    }
    val accent = when (mark) {
        WatchMark.ALARM -> SurakshaColors.Red
        WatchMark.LISTENING -> SurakshaColors.Amber
        else -> SurakshaColors.Teal
    }

    if (reading) {
        TranscriptScreen(lines = state.transcript, alarm = alarm, onClose = { reading = false })
        return
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    if (alarm) listOf(Color(0xFF2A0D10), Color(0xFF120508))
                    else listOf(Color(0xFF0C1926), Color(0xFF070D14))
                )
            )
    ) {
        TimeText()
        // A round 396px screen cannot show every control at once, so the face scrolls.
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 30.dp),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                text = if (alarm) "SOS" else "SURAKSHA",
                color = accent,
                fontSize = 13.sp,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = 3.sp,
            )

            Spacer(modifier = Modifier.height(10.dp))
            SurakshaMark(mark = mark)
            Spacer(modifier = Modifier.height(10.dp))

            Text(
                text = state.statusMessage,
                style = MaterialTheme.typography.body2,
                color = if (alarm) Color(0xFFFECACA) else SurakshaColors.Ink,
                textAlign = TextAlign.Center,
                maxLines = 2,
            )

            val caption = when {
                state.measuringVitals -> "Stay still · snug fit"
                !state.vitalsLine.isNullOrBlank() && state.vitalsLine != "Vitals unavailable" -> state.vitalsLine
                state.fallArmed && !alarm -> "Fall detection on"
                else -> null
            }
            if (caption != null) {
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = caption,
                    fontSize = 11.sp,
                    color = SurakshaColors.InkFaint,
                    textAlign = TextAlign.Center,
                    maxLines = 1,
                )
            }

            // Her words, one line at a time while she is saying them (see SpokenLine). The full
            // reply is not put on screen at all: it is kept for the transcript, which is where
            // reading belongs.
            if (state.spokenLine.isNotBlank()) {
                Spacer(modifier = Modifier.height(10.dp))
                SpokenLine(line = state.spokenLine, index = state.spokenLineIndex, alarm = alarm)
            }

            Spacer(modifier = Modifier.height(16.dp))

            // The one action that matters right now, and nothing else at this size.
            PrimaryAction(
                label = when {
                    listening -> "Send now"
                    state.surakshaLive -> "Suraksha…"
                    alarm -> "Talk to Suraksha"
                    else -> "Check in"
                },
                accent = if (listening) SurakshaColors.Amber else SurakshaColors.TealDim,
                enabled = !state.surakshaLive || listening,
                showSendGlyph = listening,
                onClick = {
                    when {
                        listening -> onSendNow()
                        !state.surakshaLive -> onCheckIn()
                    }
                },
            )
            Spacer(modifier = Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
            ) {
                // Once she has stopped talking, what she said is still there to be read. This is
                // the whole reason the transcript is kept: a watch speaker in a noisy room.
                if (state.transcript.isNotEmpty() && !state.recording) {
                    SecondaryAction(
                        label = "Read",
                        kind = MiniKind.READ,
                        tint = SurakshaColors.TealDim,
                        enabled = true,
                        onClick = { reading = true },
                    )
                }
                SecondaryAction(
                    label = "I'm okay",
                    kind = MiniKind.CHECK,
                    tint = SurakshaColors.Green,
                    enabled = true,
                    onClick = onImOkay,
                )
                if (!state.surakshaLive && !alarm) {
                    SecondaryAction(
                        label = "Fall",
                        kind = MiniKind.FALL,
                        tint = SurakshaColors.Red,
                        enabled = true,
                        onClick = onSimulateFall,
                    )
                }
            }
        }
    }
}

/** A wide, soft-cornered action — the thing her thumb lands on without aiming. */
@Composable
private fun PrimaryAction(
    label: String,
    accent: Color,
    enabled: Boolean,
    showSendGlyph: Boolean,
    onClick: () -> Unit,
) {
    Button(
        onClick = onClick,
        enabled = enabled,
        colors = ButtonDefaults.buttonColors(
            backgroundColor = accent,
            contentColor = Color(0xFF06131A),
            disabledBackgroundColor = Color(0xFF16202C),
            disabledContentColor = SurakshaColors.InkFaint,
        ),
        modifier = Modifier
            .fillMaxWidth()
            .height(46.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
            if (showSendGlyph) {
                MiniGlyph(kind = MiniKind.SEND, color = Color(0xFF06131A), size = 16)
                Spacer(modifier = Modifier.size(6.dp))
            }
            Text(text = label, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
        }
    }
}

/** Small round controls, with their label underneath so nothing depends on recognising a glyph. */
@Composable
private fun SecondaryAction(
    label: String,
    kind: MiniKind,
    tint: Color,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Button(
            onClick = onClick,
            enabled = enabled,
            colors = ButtonDefaults.buttonColors(
                backgroundColor = Color(0xFF172433),
                contentColor = tint,
                disabledBackgroundColor = Color(0xFF131C27),
                disabledContentColor = SurakshaColors.InkFaint,
            ),
            modifier = Modifier.size(44.dp),
        ) {
            MiniGlyph(kind = kind, color = if (enabled) tint else SurakshaColors.InkFaint, size = 18)
        }
        Spacer(modifier = Modifier.height(3.dp))
        Text(text = label, fontSize = 10.sp, color = SurakshaColors.InkFaint)
    }
}
