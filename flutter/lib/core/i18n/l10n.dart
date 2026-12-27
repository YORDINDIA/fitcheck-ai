import 'package:flutter/widgets.dart';

import '../../l10n/generated/app_localizations.dart';
import 'locale_registry.dart';

export '../../l10n/generated/app_localizations.dart';

/// Shorthand for the generated localizations.
///
/// `context.l10n.wardrobeTitle` reads better than
/// `AppLocalizations.of(context).wardrobeTitle` at every call site, and the
/// non-nullable getter means a missing delegate is a build error rather than a
/// null check at 200 call sites.
extension AppLocalizationsContext on BuildContext {
  AppLocalizations get l10n => AppLocalizations.of(this);

  /// The native name of the locale currently rendered.
  String get localeNativeName {
    final entry = LocaleRegistry.forLocale(Localizations.localeOf(this));
    return entry?.nativeName ?? Localizations.localeOf(this).toLanguageTag();
  }
}
