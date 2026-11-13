import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

/** Values from wear-os/local.properties (never committed): the API origin and the device key. */
val localProps = Properties().apply {
    val file = rootProject.file("local.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

/** The Suraksha API: the API Gateway URL when deployed, or a LAN origin the watch can reach. */
val surakshaApi: String = localProps.getProperty("suraksha.api")
    ?.trim()
    ?.trimEnd('/')
    ?.takeIf { it.isNotEmpty() }
    ?: "http://10.0.2.2:8002" // the emulator's view of the host machine

val surakshaDeviceKey: String = localProps.getProperty("suraksha.deviceKey")?.trim().orEmpty()

android {
    namespace = "org.suraksha.wear"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.suraksha.wear"
        minSdk = 30
        targetSdk = 35
        versionCode = 14
        versionName = "3.1.0"
        buildConfigField("String", "SURAKSHA_API", "\"$surakshaApi\"")
        buildConfigField("String", "SURAKSHA_DEVICE_KEY", "\"$surakshaDeviceKey\"")
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    lint {
        // The watch is built in CI without the optional Samsung SpO₂ AAR.
        abortOnError = true
        checkReleaseBuilds = false
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    // The watch face animates its own state mark, so animation-core is declared rather than
    // relied on as a transitive of wear-compose.
    implementation("androidx.compose.animation:animation")
    implementation("androidx.wear.compose:compose-material:1.4.0")
    implementation("androidx.wear.compose:compose-foundation:1.4.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.core:core-ktx:1.13.1")

    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-guava:1.9.0")

    // Heart rate + daily steps (Galaxy Watch / Wear OS)
    implementation("androidx.health:health-services-client:1.0.0")

    // Optional SpO₂: drop samsung-health-sensor-api.aar into app/libs/ (see libs/README.md)
    implementation(fileTree(mapOf("dir" to "libs", "include" to listOf("*.aar"))))

    debugImplementation("androidx.compose.ui:ui-tooling")
}
