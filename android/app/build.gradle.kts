// SPPD Modder for Android: the Canvas plugin manager with its own Python, shown in a WebView.
// Build:  cd android && gradle assembleDebug   (needs the Android SDK; see ../docs/ANDROID.md)

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "io.github.sppdmodder"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.sppdmodder"
        minSdk = 24
        targetSdk = 35
        versionCode = 4
        versionName = "0.3.1"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        // Device tests (src/androidTest): need a device with both test games installed;
        // see ../docs/DEVICE_TESTING.md and run-device-tests.sh.
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all {
                // Robolectric downloads an Android runtime jar on first use. Where Maven Central is
                // not reachable, pass a mirror:  -ProbolectricRepo=https://...
                findProperty("robolectricRepo")?.let { repo ->
                    it.systemProperty("robolectric.dependency.repo.url", repo.toString())
                }
            }
        }
    }

    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/canvasAssets"))
}

dependencies {
    // GameLink client: talks to games that embed the GameLink SDK (the test game).
    implementation(project(":gamelink"))
    testImplementation("junit:junit:4.13.2")
    // Robolectric runs the overlay and detection code on the JVM (no emulator needed).
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}

chaquopy {
    defaultConfig {
        version = "3.13"
        findProperty("buildPython")?.let { buildPython(it.toString()) }
    }
}

// Pack the Canvas framework and plugins from the repository root into the app as one zip.
// The app unpacks it on first start (and after each update).
val packCanvas by tasks.registering(Zip::class) {
    from(rootDir.parentFile) {
        include("canvas.py", "canvas/**", "plugins/**")
        exclude("**/__pycache__/**", "**/*.pyc")
    }
    archiveFileName.set("canvas-app.zip")
    destinationDirectory.set(layout.buildDirectory.dir("generated/canvasAssets"))
}
tasks.named("preBuild") { dependsOn(packCanvas) }
