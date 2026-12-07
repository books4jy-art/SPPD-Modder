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
        versionCode = 3
        versionName = "0.3.0"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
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

    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/canvasAssets"))
}

dependencies {
    testImplementation("junit:junit:4.13.2")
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
