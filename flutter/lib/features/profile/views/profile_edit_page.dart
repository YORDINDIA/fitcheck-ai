import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import '../../../core/constants/app_constants.dart';
import '../../../core/i18n/l10n.dart';
import '../../../core/utils/error_handler.dart';
import '../../../core/utils/form_validation.dart';
import '../../../core/widgets/app_ui.dart';
import '../../auth/providers/auth_provider.dart';
import '../repositories/profile_repository.dart';
import 'profile_content.dart' show ProfileAvatar;

final profileRepositoryProvider = Provider<ProfileRepository>(
  (ref) => ProfileRepository(),
);

/// Name, photo and optional birth details.
class ProfileEditPage extends ConsumerStatefulWidget {
  const ProfileEditPage({super.key});

  @override
  ConsumerState<ProfileEditPage> createState() => _ProfileEditPageState();
}

class _ProfileEditPageState extends ConsumerState<ProfileEditPage> {
  final _formKey = GlobalKey<FormState>();
  final _imagePicker = ImagePicker();
  ProfileRepository get _repository => ref.read(profileRepositoryProvider);

  late final TextEditingController _nameController;
  late final TextEditingController _birthDateController;
  late final TextEditingController _birthTimeController;
  late final TextEditingController _birthPlaceController;

  /// What the server is known to hold for each field.
  final Map<TextEditingController, String> _loaded = {};

  /// Fields sent by a save that failed here. The server may hold either value,
  /// so they are sent again whether they differ or not.
  final Set<TextEditingController> _unconfirmed = {};
  File? _newAvatar;
  bool _saving = false;
  String? _currentAvatarUrl;

  @override
  void initState() {
    super.initState();
    final user = ref.read(authProvider).user;
    _nameController = TextEditingController(text: user?.fullName ?? '');
    _birthDateController = TextEditingController(text: user?.birthDate ?? '');
    _birthTimeController = TextEditingController(
      text: _toTimeInput(user?.birthTime),
    );
    _birthPlaceController = TextEditingController(text: user?.birthPlace ?? '');
    for (final c in [
      _nameController,
      _birthDateController,
      _birthTimeController,
      _birthPlaceController,
    ]) {
      _loaded[c] = c.text;
    }
    _currentAvatarUrl = user?.avatarUrl;
    _loadProfileDetails();
  }

  @override
  void dispose() {
    _nameController.dispose();
    _birthDateController.dispose();
    _birthTimeController.dispose();
    _birthPlaceController.dispose();
    super.dispose();
  }

  /// Takes a server value, but keeps what the user already typed.
  void _fill(TextEditingController c, String value) {
    if (c.text == _loaded[c]) c.text = value;
    _loaded[c] = value;
  }

  /// The text to send, or null when the user did not change it. A field whose
  /// server value never loaded must not be cleared because it looks empty.
  String? _edited(TextEditingController c) {
    final text = c.text.trim();
    if (text == _loaded[c]?.trim() && !_unconfirmed.contains(c)) return null;
    _unconfirmed.add(c);
    return text;
  }

  Future<void> _loadProfileDetails() async {
    try {
      final profile = await _repository.getProfile();
      if (!mounted) return;
      final fullName = profile['full_name']?.toString();
      final avatarUrl = profile['avatar_url']?.toString();
      setState(() {
        if (fullName != null && fullName.isNotEmpty) {
          _fill(_nameController, fullName);
        }
        _fill(_birthDateController, profile['birth_date']?.toString() ?? '');
        _fill(
          _birthTimeController,
          _toTimeInput(profile['birth_time']?.toString()),
        );
        _fill(_birthPlaceController, profile['birth_place']?.toString() ?? '');
        if (avatarUrl != null && avatarUrl.isNotEmpty) {
          _currentAvatarUrl = avatarUrl;
        }
      });
    } catch (_) {
      // The cached profile values stay in the form.
    }
  }

  Future<void> _pickAvatar() async {
    final image = await _imagePicker.pickImage(
      source: ImageSource.gallery,
      maxWidth: 512,
      maxHeight: 512,
      imageQuality: 85,
    );
    if (image != null && mounted) {
      setState(() => _newAvatar = File(image.path));
    }
  }

  Future<void> _saveChanges() async {
    if (_saving || !validateAndReveal(_formKey)) return;
    // Captured before the first await: the snackbar outlives the widget.
    final l10n = context.l10n;
    if (_birthDateController.text.trim().isEmpty &&
        _birthTimeController.text.trim().isNotEmpty) {
      ErrorHandler.showValidation(
        l10n.profileBirthDateNeededBody,
        title: l10n.profileBirthDateNeededTitle,
      );
      return;
    }
    setState(() => _saving = true);
    try {
      String? avatarUrl;
      if (_newAvatar case final file?) {
        avatarUrl = await _repository.uploadAvatar(file);
      }
      final name = _edited(_nameController);
      final birthDate = _edited(_birthDateController);
      final birthTime = _edited(_birthTimeController);
      final birthPlace = _edited(_birthPlaceController);
      final result = await _repository.updateProfile(
        fullName: name,
        avatarUrl: avatarUrl,
        birthDate: birthDate,
        birthTime: _toApiTime(birthTime),
        birthPlace: birthPlace,
      );
      final meta = result['meta'];
      final skipped =
          meta is Map<String, dynamic> && meta['skipped_fields'] is List
          ? (meta['skipped_fields'] as List).map((e) => e.toString()).toSet()
          : const <String>{};
      _unconfirmed.clear();
      for (final (field, controller, sent) in [
        ('full_name', _nameController, name),
        ('birth_date', _birthDateController, birthDate),
        ('birth_time', _birthTimeController, birthTime),
        ('birth_place', _birthPlaceController, birthPlace),
      ]) {
        if (sent != null && !skipped.contains(field)) {
          _loaded[controller] = sent;
        }
      }
      await ref.read(authProvider.notifier).refreshUser();
      if (!mounted) return;
      if (skipped.any(
        (f) => f == 'birth_date' || f == 'birth_time' || f == 'birth_place',
      )) {
        ErrorHandler.showWarning(
          l10n.profilePartlySavedBody,
          title: l10n.profilePartlySavedTitle,
        );
        setState(() => _saving = false);
        return;
      }
      ErrorHandler.showSuccess(
        l10n.profileSavedBody,
        title: l10n.itemEditSavedTitle,
      );
      Navigator.pop(context);
    } catch (e, stack) {
      ErrorHandler.showError(
        e,
        title: l10n.itemEditNotSaved,
        stackTrace: stack,
      );
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final tokens = PaperTokens.of(context);
    final text = Theme.of(context).textTheme;
    final l10n = context.l10n;
    final user = ref.watch(authProvider.select((s) => s.user));
    const gap = SizedBox(height: AppConstants.spacing16);
    final avatar = _newAvatar;
    final url = _currentAvatarUrl;

    return PaperStockScope(
      stock: PaperStockId.stone,
      child: Scaffold(
        appBar: AppBar(
          title: Text(l10n.profileEditTitle),
          actions: [
            Padding(
              padding: const EdgeInsetsDirectional.only(end: AppConstants.spacing8),
              child: TextButton(
                onPressed: _saving ? null : _saveChanges,
                child: _saving
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(l10n.actionSave),
              ),
            ),
          ],
        ),
        body: AppPageBackground(
          child: SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(
              AppConstants.spacing16,
              AppConstants.spacing8,
              AppConstants.spacing16,
              AppConstants.spacing32 + MediaQuery.paddingOf(context).bottom,
            ),
            child: Form(
              key: _formKey,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  PaperSurface(
                    semanticLabel: l10n.profileChangePhoto,
                    onTap: _saving ? null : _pickAvatar,
                    child: Row(
                      children: [
                        if (avatar != null)
                          ClipOval(
                            child: Image.file(
                              avatar,
                              width: 72,
                              height: 72,
                              fit: BoxFit.cover,
                            ),
                          )
                        else
                          ProfileAvatar(
                            user: user?.copyWith(avatarUrl: url),
                            radius: 36,
                          ),
                        const SizedBox(width: AppConstants.spacing16),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(l10n.profilePhotoLabel, style: text.titleMedium),
                              Text(
                                l10n.profilePhotoHint,
                                style: text.bodySmall?.copyWith(
                                  color: tokens.textMuted,
                                ),
                              ),
                            ],
                          ),
                        ),
                        Icon(
                          Icons.photo_camera_outlined,
                          color: tokens.textSecondary,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: AppConstants.spacing24),
                  TextFormField(
                    controller: _nameController,
                    enabled: !_saving,
                    textCapitalization: TextCapitalization.words,
                    decoration: InputDecoration(labelText: l10n.authName),
                    validator: (value) => (value?.trim().isEmpty ?? true)
                        ? l10n.authEnterName
                        : null,
                  ),
                  gap,
                  TextFormField(
                    controller: _birthDateController,
                    readOnly: true,
                    enabled: !_saving,
                    onTap: () => _pickBirthDate(context),
                    decoration: InputDecoration(
                      labelText: l10n.profileBirthDateLabel,
                      suffixIcon: Icon(Icons.calendar_today_outlined),
                    ),
                  ),
                  gap,
                  TextFormField(
                    controller: _birthTimeController,
                    readOnly: true,
                    enabled: !_saving,
                    onTap: () => _pickBirthTime(context),
                    decoration: InputDecoration(
                      labelText: l10n.profileBirthTimeLabel,
                      helperText: l10n.profileBirthTimeHelper,
                      suffixIcon: Icon(Icons.schedule_outlined),
                    ),
                  ),
                  gap,
                  TextFormField(
                    controller: _birthPlaceController,
                    enabled: !_saving,
                    textCapitalization: TextCapitalization.words,
                    decoration: InputDecoration(
                      labelText: l10n.profileBirthPlaceLabel,
                      hintText: l10n.profileBirthPlaceHint,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _pickBirthDate(BuildContext context) async {
    final now = DateTime.now();
    final current =
        DateTime.tryParse(_birthDateController.text) ?? DateTime(1995, 1, 1);
    final picked = await showDatePicker(
      context: context,
      initialDate: current,
      firstDate: DateTime(1900),
      lastDate: DateTime(now.year, now.month, now.day),
    );
    if (picked != null) {
      _birthDateController.text = picked.toIso8601String().split('T').first;
    }
  }

  Future<void> _pickBirthTime(BuildContext context) async {
    final current =
        _parseTimeOfDay(_birthTimeController.text) ??
        const TimeOfDay(hour: 9, minute: 0);
    final picked = await showTimePicker(context: context, initialTime: current);
    if (picked != null) {
      final hour = picked.hour.toString().padLeft(2, '0');
      final minute = picked.minute.toString().padLeft(2, '0');
      _birthTimeController.text = '$hour:$minute';
    }
  }

  TimeOfDay? _parseTimeOfDay(String value) {
    final trimmed = value.trim();
    if (trimmed.isEmpty) return null;
    final parts = trimmed.split(':');
    if (parts.length < 2) return null;
    final hour = int.tryParse(parts[0]);
    final minute = int.tryParse(parts[1]);
    if (hour == null || minute == null) return null;
    return TimeOfDay(hour: hour, minute: minute);
  }

  /// API format (HH:mm:ss). Null (unchanged) and '' (clear) pass through.
  String? _toApiTime(String? value) =>
      value?.length == 5 ? '$value:00' : value;

  String _toTimeInput(String? value) {
    if (value == null || value.isEmpty) return '';
    return value.length >= 5 ? value.substring(0, 5) : value;
  }
}
