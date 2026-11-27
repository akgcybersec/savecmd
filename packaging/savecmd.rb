# Homebrew formula for savecmd.
#
# Because "savecmd" is a single-file, dependency-free script, this installs it
# directly rather than building a virtualenv. Host it in a personal tap:
#
#   1. Create a repo named  homebrew-savecmd  on GitHub.
#   2. Put this file at  Formula/savecmd.rb  in it.
#   3. Users then run:  brew install akgcybersec/savecmd/savecmd
#
# Fill in `sha256` after tagging v1.0.0:
#   curl -L https://github.com/akgcybersec/savecmd/archive/refs/tags/v1.0.0.tar.gz | shasum -a 256
class Savecmd < Formula
  desc "Save shell commands and recall them with a hotkey picker, organized into groups"
  homepage "https://github.com/akgcybersec/savecmd"
  url "https://github.com/akgcybersec/savecmd/archive/refs/tags/v1.0.0.tar.gz"
  sha256 "REPLACE_WITH_TARBALL_SHA256"
  license "MIT"

  depends_on "python@3.12"

  def install
    bin.install "savecmd.py" => "savecmd"
  end

  def caveats
    <<~EOS
      Enable the Ctrl-G / Alt-S hotkeys by adding to your shell rc file:
        eval "$(savecmd --init zsh)"     # ~/.zshrc
        eval "$(savecmd --init bash)"    # ~/.bashrc
    EOS
  end

  test do
    assert_match "savecmd 1.0.0", shell_output("#{bin}/savecmd --version")
  end
end
