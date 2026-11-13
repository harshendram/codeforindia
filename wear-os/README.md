# Suraksha on the wrist — Wear OS (Galaxy Watch 4+)

Kotlin + Jetpack Compose for Wear OS. Everything that has to keep working when the watch face is not
on screen — fall detection, the spoken conversation, the reminders Suraksha says first — lives in
`SurakshaBrain`, kept alive by a foreground service (`SurakshaWatchService`). The activity only draws
the face.

## What it does

| Moment | Watch → API | What she experiences |
|---|---|---|
| She taps **Check in** | `POST /suraksha/watch/voice` (no audio) | Suraksha speaks first, asks about any medicine not yet taken, listens ~6 s per answer, and lets her go after a short exchange. Same companion agent and conversation as the tablet. |
| She speaks | `POST /suraksha/watch/voice` (16 kHz WAV, `turn`) | Transcribed (Sarvam Saaras), answered by the companion agent, spoken back (Sarvam Bulbul, Polly fallback). |
| A reminder or medicine check is due | `GET /suraksha/watch/pending` every 60 s | The watch buzzes and speaks it; her answer is sent with `reply_to`, so "हाँ, ले ली" is recorded as the dose taken. |
| The accelerometer sees a fall | `POST /suraksha/watch` `{kind: "fall"}` | The face turns red and Suraksha asks *"क्या आप उठ सकती हैं?"* on her wrist. If she cannot get up, the nearest family member is phoned and messaged. |
| First movement of the day | `POST /suraksha/watch` `{kind: "wake"}` | Schedules "after I wake up" reminders and the morning check-in. |
| She taps **I'm okay** | `POST /suraksha/watch` `{kind: "im_okay"}` | Stops any check or escalation in progress. |

Fall detection (`health/FallDetector.kt`) needs both an impact and either free-fall before it or
stillness after it, so a hand meeting a table is not a fall. It is disarmed while she is talking to
Suraksha and re-armed a minute after a fall conversation ends.

## Configure

Copy `local.properties.example` to `local.properties` (never committed):

```properties
suraksha.api=https://xxxxxxxx.execute-api.us-east-1.amazonaws.com
suraksha.deviceKey=<device key from the Secrets Manager bundle>
```

For a local API, use the laptop's LAN address (e.g. `http://192.168.1.42:8002`) on a network the watch
can reach. The emulator default is `http://10.0.2.2:8002`.

## Build

```bash
./gradlew :app:assembleDebug   # APK in app/build/outputs/apk/debug/
./gradlew :app:lintDebug
```

Open the `wear-os/` folder in Android Studio to install on a watch over Wi-Fi debugging.

## Vitals

| Signal | API | Notes |
|---|---|---|
| Heart rate | Health Services `MeasureClient` | Spot measure during a check-in |
| Steps | Health Services passive `STEPS_DAILY` (step counter fallback) | |
| SpO₂ | Samsung Health Sensor SDK `SPO2_ON_DEMAND` | Optional AAR in `app/libs/`, see `app/libs/README.md` |

Only real readings are sent. A reading the sensor could not take is omitted, never filled in.

## Code map

```
org.suraksha.wear
├─ MainActivity / SurakshaViewModel   the face, and her taps
├─ suraksha/SurakshaBrain              conversation, fall response, reminders on the wrist
├─ suraksha/SurakshaWatchService       foreground service; raises the face on a fall
├─ data/SurakshaHttp                   API client (device-key auth)
├─ audio/AudioBridge                   16 kHz WAV capture and clip playback
├─ health/                             fall, wake and vitals sensors
└─ ui/                                 watch face, spoken-line pacing, transcript
```
