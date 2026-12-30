cask "tunnelscout" do
  arch arm: "arm64", intel: "x64"

  version "2.0.6"
  sha256 arm:   "d2bcfb680d1f0bfe4113f1f8c198e3279aeb73740d2e63e0bb4c820d952b8695",
         intel: "b9aafbc3661ff12371073cc6676cba1ef8767fbdbf3931f392e628f95600b7e6"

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
