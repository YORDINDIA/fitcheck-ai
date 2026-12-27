/// App-wide constants
class AppConstants {
  AppConstants._();

  // Support / Legal
  static const String supportEmail = 'support@fitcheckaiapp.com';
  static const String supportUrl = 'https://fitcheckaiapp.com/support';
  static const String privacyPolicyUrl = 'https://fitcheckaiapp.com/privacy';
  static const String termsOfServiceUrl = 'https://fitcheckaiapp.com/terms';



  // Spacing
  static const double spacing4 = 4.0;
  static const double spacing6 = 6.0;
  static const double spacing8 = 8.0;
  static const double spacing12 = 12.0;
  static const double spacing16 = 16.0;
  static const double spacing20 = 20.0;
  static const double spacing24 = 24.0;
  static const double spacing32 = 32.0;

  // Border Radius
  static const double radius8 = 8.0;
  static const double radius12 = 12.0;
  static const double radius16 = 16.0;
  static const double radius24 = 24.0;

  // Icon Sizes
  static const double iconSmall = 16.0;

  // Debounce durations
  static const Duration searchDebounceDuration = Duration(milliseconds: 300);

  // Layout
  /// Max content width for phone-first layouts on tablets / desktop web.
  /// Pages (shell tabs and subpages) are centered and capped at this width so
  /// cards and grids do not stretch edge-to-edge on large screens. Phones are
  /// already narrower than this, so the cap is a no-op there.
  static const double maxContentWidth = 720;
}
