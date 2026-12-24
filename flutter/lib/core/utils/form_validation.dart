import 'package:flutter/widgets.dart';

/// Validates the form and scrolls to its first invalid field, so an error is
/// never off screen. True when the form is valid.
///
/// Only mounted fields are validated: a form longer than the screen needs a
/// SingleChildScrollView, because a ListView unmounts what it scrolls away.
bool validateAndReveal(GlobalKey<FormState> form) {
  final invalid = form.currentState!.validateGranularly();
  if (invalid.isEmpty) return true;
  final field = invalid.first.context;
  Scrollable.ensureVisible(
    field,
    alignment: 0.3,
    duration: MediaQuery.disableAnimationsOf(field)
        ? Duration.zero
        : const Duration(milliseconds: 250),
  );
  return false;
}
