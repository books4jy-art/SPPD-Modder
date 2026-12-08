// GameLink SDK: what a game embeds so that SPPD Modder can host it (docs/GAME_HOST.md).
// Only games that include this library and export its service can be hosted this way.
plugins { id("com.android.library") }

android {
    namespace = "io.github.sppdmodder.gamelink"
    compileSdk = 35
    defaultConfig { minSdk = 24 }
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
