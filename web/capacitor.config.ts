import type { CapacitorConfig } from "@capacitor/cli";

// The phone app is the built website in a native shell. See "The Android app" in the README.
const config: CapacitorConfig = {
  appId: "app.twiggy.genie",
  appName: "Chakh",
  webDir: "dist",
  plugins: {
    SystemBars: { style: "LIGHT", initialViewportFitValueHint: "cover" }, // dark clock and battery on our white page
    LocalNotifications: { smallIcon: "ic_notification", iconColor: "#00606E" },
  },
};

export default config;
