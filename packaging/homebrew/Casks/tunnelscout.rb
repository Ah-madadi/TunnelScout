cask "tunnelscout" do
  arch arm: "arm64", intel: "x64"

  version "2.0.13"
  sha256 arm:   "7d571bb531f0a2af3eb3b03102c4a7839cc39b788801b756ce8a8de3c89c7c68",
         intel: "2e557df4ebcdd8ba81dea5fb1429ccfcdf34ac3fbaf3ff00bbec5d062db5eb2f"

  url "https://github.com/Ah-madadi/TunnelScout/releases/download/v#{version}/TunnelScout-macos-#{arch}.dmg"
  name "TunnelScout"
  desc "Find the Windscribe servers, protocols, and speeds that actually work"
  homepage "https://github.com/Ah-madadi/TunnelScout"

  livecheck do
    url :url
    strategy :github_latest
  end

  app "TunnelScout.app"

  zap trash: [
    "~/Library/Application Support/TunnelScout",
    "~/Library/Preferences/com.ahmadadi.tunnelscout.plist",
  ]

  caveats <<~EOS
    TunnelScout requires the official Windscribe desktop app (windscribe-cli).
    Because this macOS bundle is currently ad-hoc signed, if Gatekeeper blocks launch run:
      xattr -dr com.apple.quarantine /Applications/TunnelScout.app
  EOS
end
