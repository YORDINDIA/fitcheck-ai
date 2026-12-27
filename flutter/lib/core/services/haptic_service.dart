import 'package:flutter/services.dart';

/// Service for providing haptic feedback throughout the app
/// Enhances user experience with tactile feedback for interactions
class HapticService {

  /// Light haptic feedback for subtle interactions
  /// Use for: selection, focus changes, light taps
  static void lightImpact() {
    try {
      HapticFeedback.lightImpact();
    } catch (_) {
      // Haptics may not be available on all devices
    }
  }

  /// Medium haptic feedback for standard interactions
  /// Use for: button presses, confirmation actions
  static void mediumImpact() {
    try {
      HapticFeedback.mediumImpact();
    } catch (_) {
      // Haptics may not be available on all devices
    }
  }

  /// Convenience method for favorite action
  static void favorite() => lightImpact();

  /// Convenience method for delete action
  static void delete() => mediumImpact();

}
