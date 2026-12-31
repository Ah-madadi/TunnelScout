cask "tunnelscout" do
  arch arm: "arm64", intel: "x64"

  version "2.0.7"
  sha256 arm:   "d6aeec7de969f747df40809c9983ee9ab5d9883ea36e1dd8c2e5b78dafebf7d5",
         intel: "e6a58fa8e596c44735f7e64e50c95a7d5841d4d821b401f7046d7cca77929dc0"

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
