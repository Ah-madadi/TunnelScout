cask "tunnelscout" do
  arch arm: "arm64", intel: "x64"

  version "2.0.11"
  sha256 arm:   "943348634c26835115f0b4efa9b1dbbb859d5a262876c8f40c472bba5e509bd8",
         intel: "c4473a3bd97c9ab3a196011f5a826188f14919af75fcba35295e09d6e1121436"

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
