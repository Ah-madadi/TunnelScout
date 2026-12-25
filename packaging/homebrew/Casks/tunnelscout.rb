cask "tunnelscout" do
  arch arm: "arm64", intel: "x64"

  version "2.0.4"
  sha256 arm:   "71d11314c64842d99a8be265e0b985c032307a89754328a4edd5c7dad8f94571",
         intel: "a7d3517ccaeb20de685d53560706ccb85dff240b85f4cdce354b07d3d69757e4"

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
