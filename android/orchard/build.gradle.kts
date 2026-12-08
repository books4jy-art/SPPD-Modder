// Pocket Orchard: the second fictional test game. It does NOT use GameLink: it offers its own,
// independently designed interface (Orchard Wire, a text protocol on a local socket), so that the
// SPPD Modder host can be tested against two different integration technologies.
plugins { id("com.android.application") }

android {
    namespace = "io.github.sppdmodder.orchard"
    compileSdk = 35
    defaultConfig {
        applicationId = "io.github.sppdmodder.orchard"
        minSdk = 24
        targetSdk = 35
        versionCode = 21
        // Override for device tests of an unsupported version:  -PorchardVersion=3.0.0
        versionName = (findProperty("orchardVersion") ?: "2.1.0").toString()
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all { t -> findProperty("robolectricRepo")?.let { t.systemProperty("robolectric.dependency.repo.url", it.toString()) } }
        }
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.test:core:1.6.1")
}
