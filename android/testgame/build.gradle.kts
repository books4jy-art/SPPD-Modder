// SPPD Modder Test Game: a tiny game we wrote, which embeds the GameLink SDK so that the
// SPPD Modder host can launch, read, change and close it. It is the host's proof of concept;
// it has nothing to do with Phone Destroyer.
plugins { id("com.android.application") }

android {
    namespace = "io.github.sppdmodder.testgame"
    compileSdk = 35
    defaultConfig {
        applicationId = "io.github.sppdmodder.testgame"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"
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
    implementation(project(":gamelink"))
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.test:core:1.6.1")
}
