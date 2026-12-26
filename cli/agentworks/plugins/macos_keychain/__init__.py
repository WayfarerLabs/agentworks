"""The opt-in native macOS Keychain secret backend."""

from agentworks.plugins.base import Plugin
from agentworks.plugins.macos_keychain.backend import MacOSKeychainBackend

PLUGIN = Plugin(
    name="macos-keychain",
    description="native macOS file-keychain secret backend",
    capabilities={"secret-backend": (MacOSKeychainBackend,)},
)
