// ignore_for_file: experimental_member_use

import 'dart:async';
import 'dart:math';

import 'package:dio/dio.dart';
import 'package:file_selector/file_selector.dart' as fs;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart' show SemanticsBinding, SemanticsHandle;
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:uuid/uuid.dart';

import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_editor.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/media_pipeline_progress.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/utils/money.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/application/course_editor_reconciliation.dart';
import 'package:aveli/features/studio/application/course_editor_exercise_reorder.dart';
import 'package:aveli/features/studio/application/course_editor_state.dart';
import 'package:aveli/features/studio/application/course_editor_tree_builder.dart';
import 'package:aveli/features/studio/application/course_editor_tree_presentation.dart';
import 'package:aveli/features/studio/presentation/lesson_video_orientation_toggle.dart';
import 'package:aveli/features/studio/presentation/studio_phone_width_gate.dart';
import 'package:aveli/features/editor/widgets/file_picker_web.dart'
    as web_picker;
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_freshness.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_editor_row.dart';
import 'package:aveli/features/studio/application/studio_upload_queue.dart';
import 'package:aveli/features/studio/domain/course_editor_tree.dart';
import 'package:aveli/features/studio/presentation/editor_media_controls.dart';
import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/widgets/lesson_video_shell.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/landing/application/landing_providers.dart'
    as landing;
import 'package:aveli/features/courses/application/course_providers.dart'
    show coursesProvider;
import 'package:aveli/features/home/application/home_audio_controller.dart'
    show homeAudioProvider;
import 'package:aveli/features/home/application/home_entry_view_provider.dart'
    show homeEntryViewProvider;
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/lesson_editor_frame_timing_observer.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';
import 'package:aveli/core/observability/lesson_editor_runtime_timeline.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/features/studio/widgets/cover_upload_card.dart';
import 'package:aveli/features/studio/widgets/wav_replace_dialog.dart';
import 'package:aveli/features/studio/widgets/wav_upload_card.dart';
import 'package:aveli/shared/utils/lesson_media_render_telemetry.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview_cache.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview_hydration.dart';
import 'package:aveli/features/studio/presentation/lesson_media_preview_identity.dart';
import 'package:aveli/features/studio/presentation/lesson_editor_test_id_dom.dart'
    as lesson_editor_test_id_dom;

@visibleForTesting
String selectCourseCoverRenderSource({
  required String? resolvedUrl,
  required Uint8List? localPreviewBytes,
}) {
  if (resolvedUrl != null && resolvedUrl.isNotEmpty) {
    return 'resolved_url';
  }
  return 'empty';
}

String? safeString(Map<dynamic, dynamic>? source, Object key) {
  if (source == null) return null;
  final value = source[key];
  if (value is String) {
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }
  if (value == null) return null;
  final normalized = value.toString().trim();
  return normalized.isEmpty ? null : normalized;
}

bool? safeBool(Map<dynamic, dynamic>? source, Object key) {
  if (source == null) return null;
  final value = source[key];
  if (value is bool) return value;
  if (value is num) return value != 0;
  if (value is String) {
    final normalized = value.trim().toLowerCase();
    if (normalized == 'true' ||
        normalized == '1' ||
        normalized == 'yes' ||
        normalized == 'ja') {
      return true;
    }
    if (normalized == 'false' ||
        normalized == '0' ||
        normalized == 'no' ||
        normalized == 'nej') {
      return false;
    }
  }
  return null;
}

enum _LessonEditorBootPhase {
  booting,
  applyingLessonDocument,
  error,
  fullyStable,
}

enum _StudioEditorTargetKind { lesson, exercise }

class _EditorDocumentToken {
  const _EditorDocumentToken({
    required this.targetId,
    required this.selectedTargetId,
    required this.contentRequestId,
  });

  final String targetId;
  final String selectedTargetId;
  final int contentRequestId;
}

class _SpecialOfferCourseDependencyChallenge {
  const _SpecialOfferCourseDependencyChallenge({
    required this.planHash,
    required this.offerLabels,
  });

  final String planHash;
  final List<String> offerLabels;

  static _SpecialOfferCourseDependencyChallenge? fromError(Object error) {
    if (error is! DioException || error.response?.statusCode != 409) {
      return null;
    }
    final payload = _specialOfferDependencyPayload(error.response?.data);
    if (payload == null ||
        safeString(payload, 'error_code') !=
            'special_offer_course_dependency_confirmation_required') {
      return null;
    }
    final planHash = safeString(payload, 'confirmation_plan_hash');
    if (planHash == null || planHash.length != 64) {
      return null;
    }
    final offers = payload['affected_offers'];
    final labels = <String>[];
    if (offers is List) {
      for (final offer in offers) {
        if (offer is! Map) continue;
        labels.add(
          safeString(offer, 'title') ??
              safeString(offer, 'special_offer_id') ??
              'Specialerbjudande',
        );
      }
    }
    return _SpecialOfferCourseDependencyChallenge(
      planHash: planHash,
      offerLabels: labels.toSet().toList(growable: false),
    );
  }

  static Map<dynamic, dynamic>? _specialOfferDependencyPayload(Object? data) {
    if (data is! Map) {
      return null;
    }
    final detailPayload = data['detail'];
    if (detailPayload is Map) {
      return detailPayload;
    }
    return data;
  }
}

class _SpecialOfferDependencyCanceled implements Exception {
  const _SpecialOfferDependencyCanceled();
}

typedef _SpecialOfferDependencyOperation<T> =
    Future<T> Function({String? confirmationHash});

class _CourseCreateInput {
  const _CourseCreateInput({
    required this.title,
    required this.slug,
    required this.courseGroupId,
    required this.priceAmountCents,
    required this.dripEnabled,
    required this.dripIntervalDays,
  });

  final String title;
  final String slug;
  final String courseGroupId;
  final int? priceAmountCents;
  final bool dripEnabled;
  final int? dripIntervalDays;
}

class _CourseFamilySummary {
  const _CourseFamilySummary({
    required this.courseGroupId,
    required this.name,
    required this.courses,
  });

  final String courseGroupId;
  final String name;
  final List<CourseStudio> courses;
}

const String _defaultCourseFamilyName = 'Course Family';

String _courseStepLabel(int groupPosition) {
  if (groupPosition <= 0) {
    return 'Introduktion';
  }
  return 'Step $groupPosition';
}

Widget _dropdownValueLabel(String text) {
  return Align(
    alignment: AlignmentDirectional.centerStart,
    child: Text(text, maxLines: 1, overflow: TextOverflow.ellipsis),
  );
}

int? _parsePositiveIntText(String text) {
  final normalized = text.trim();
  if (normalized.isEmpty) return null;
  return int.tryParse(normalized);
}

final TextInputFormatter _courseCustomScheduleInputFormatter =
    TextInputFormatter.withFunction((oldValue, newValue) {
      final text = newValue.text;
      if (text.isEmpty || RegExp(r'^-?\d*$').hasMatch(text)) {
        return newValue;
      }
      return oldValue;
    });

enum _CustomScheduleRowValidationKind {
  missingValue,
  invalidInteger,
  negativeValue,
  firstLessonMustBeZero,
  decreasingOffset,
}

class _CustomScheduleTimelineRowState {
  const _CustomScheduleTimelineRowState({
    required this.lesson,
    required this.index,
    required this.rawValue,
    required this.unlockOffsetDays,
    required this.previousUnlockOffsetDays,
    required this.validationKind,
  });

  final LessonStudio lesson;
  final int index;
  final String rawValue;
  final int? unlockOffsetDays;
  final int? previousUnlockOffsetDays;
  final _CustomScheduleRowValidationKind? validationKind;

  bool get isFirst => index == 0;
  int get displayPosition => index + 1;

  String get dayLabel {
    final offsetDays = unlockOffsetDays;
    if (offsetDays == null) {
      return 'Dag -';
    }
    return 'Dag $offsetDays';
  }

  String? get errorText {
    switch (validationKind) {
      case _CustomScheduleRowValidationKind.missingValue:
        return 'Ange antal dagar innan uppl\u00E5sning.';
      case _CustomScheduleRowValidationKind.invalidInteger:
        return 'Ange ett heltal.';
      case _CustomScheduleRowValidationKind.negativeValue:
        return 'V\u00E4rdet kan inte vara negativt.';
      case _CustomScheduleRowValidationKind.firstLessonMustBeZero:
        return 'F\u00F6rsta lektionen m\u00E5ste starta dag 0.';
      case _CustomScheduleRowValidationKind.decreasingOffset:
        final previousOffsetDays = previousUnlockOffsetDays ?? 0;
        return 'Kan inte vara tidigare \u00E4n dag $previousOffsetDays f\u00F6r f\u00F6reg\u00E5ende lektion.';
      case null:
        return null;
    }
  }
}

class _CustomScheduleSummaryState {
  const _CustomScheduleSummaryState({
    required this.lessonCount,
    required this.startLabel,
    required this.lastLessonLabel,
  });

  final int lessonCount;
  final String startLabel;
  final String lastLessonLabel;
}

const String _courseScheduleLockedMessage =
    'Detta schema är låst eftersom kursen har deltagare.';
const String _lessonMediaContentReferenceConflictDetail =
    'Lesson media is still referenced by lesson content';
const String _lessonMediaCurrentContentReferenceMessage =
    'Ta bort mediet från lektionsinnehållet innan du raderar det permanent.';
const String _lessonMediaPersistedContentReferenceMessage =
    'Ta bort mediet från lektionsinnehållet och spara lektionen innan du '
    'raderar det permanent.';
const String _studioCorrectionRemoveBlockedCode =
    'studio_correction_remove_blocked';
const String _studioCorrectionRemoveFallbackMessage =
    'Backenden blockerade borttagningen för att skydda deltagarhistorik.';
const Map<String, String> _studioCorrectionRemoveBlockedMessages = {
  'already_retired': 'Innehållet har redan tagits bort från kursen.',
  'not_retired':
      'Innehållet måste först tas bort från kursen innan det kan raderas '
      'permanent.',
  'target_not_active_tail':
      'Bara sista lektionen eller övningen kan tas bort från en aktiv kurs.',
  'target_not_tail':
      'Bara sista lektionen eller övningen kan tas bort från kursen.',
  'completion_exists':
      'Det finns slutförandehistorik för lektionen, så den kan inte tas bort.',
  'parent_lesson_completion_exists':
      'Lektionens slutförandehistorik gör att övningen inte kan tas bort.',
  'learner_on_target_exists':
      'En deltagare är fortfarande på den här delen av kursen.',
  'active_learner_not_past_target':
      'En deltagare har inte passerat den här delen av kursen än.',
  'certification_dependency_exists':
      'Kursen har ett certifieringsberoende som blockerar borttagning.',
  'entitlement_dependency_exists':
      'Kursen har ett åtkomstberoende som blockerar borttagning.',
  'classroom_dependency_exists':
      'Kursen har ett klassrumsberoende som blockerar borttagning.',
};

String _dripAuthoringModeLabel(DripAuthoringMode mode) {
  switch (mode) {
    case DripAuthoringMode.noDripImmediateAccess:
      return 'Direkt tillgång';
    case DripAuthoringMode.legacyUniformDrip:
      return 'Fast intervall';
    case DripAuthoringMode.customLessonOffsets:
      return 'Anpassat schema';
  }
}

class _CourseDripConfigurationFields extends StatelessWidget {
  const _CourseDripConfigurationFields({
    required this.dripEnabled,
    required this.dripIntervalController,
    required this.onDripEnabledChanged,
  });

  final bool dripEnabled;
  final TextEditingController dripIntervalController;
  final ValueChanged<bool> onDripEnabledChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Lektionssläpp',
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        gap8,
        SwitchListTile.adaptive(
          contentPadding: EdgeInsets.zero,
          value: dripEnabled,
          onChanged: onDripEnabledChanged,
          title: const Text('Aktivera lektionssläpp (drip)'),
        ),
        if (dripEnabled) ...[
          gap8,
          TextField(
            controller: dripIntervalController,
            keyboardType: const TextInputType.numberWithOptions(),
            inputFormatters: [FilteringTextInputFormatter.digitsOnly],
            decoration: const InputDecoration(
              labelText: 'Antal dagar mellan lektioner',
              helperText: 'Ange ett heltal större än 0.',
            ),
          ),
          gap8,
          Text(
            'Ändringar påverkar alla nuvarande deltagare i kursen.',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.error,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ],
    );
  }
}

class _CourseCreateDialog extends StatefulWidget {
  const _CourseCreateDialog({
    required this.defaultSlug,
    required this.courseFamilies,
    required this.initialCourseGroupId,
  });

  final String defaultSlug;
  final List<CourseFamilyStudio> courseFamilies;
  final String? initialCourseGroupId;

  @override
  State<_CourseCreateDialog> createState() => _CourseCreateDialogState();
}

class _CourseCreateDialogState extends State<_CourseCreateDialog> {
  late final TextEditingController _titleController;
  late final TextEditingController _slugController;
  late final TextEditingController _priceController;
  late final TextEditingController _dripIntervalController;
  late String _selectedFamilyValue;
  bool _dripEnabled = false;
  String? _errorText;

  CourseFamilyStudio? get _selectedCourseFamily {
    for (final family in widget.courseFamilies) {
      if (family.id == _selectedFamilyValue) {
        return family;
      }
    }
    return null;
  }

  @override
  void initState() {
    super.initState();
    _titleController = TextEditingController(text: 'Ny kurs');
    _slugController = TextEditingController(text: widget.defaultSlug);
    _priceController = TextEditingController();
    _dripIntervalController = TextEditingController();
    final hasInitialFamily =
        widget.initialCourseGroupId != null &&
        widget.courseFamilies.any(
          (family) => family.id == widget.initialCourseGroupId,
        );
    _selectedFamilyValue = hasInitialFamily
        ? widget.initialCourseGroupId!
        : (widget.courseFamilies.isEmpty ? '' : widget.courseFamilies.first.id);
  }

  @override
  void dispose() {
    _titleController.dispose();
    _slugController.dispose();
    _priceController.dispose();
    _dripIntervalController.dispose();
    super.dispose();
  }

  void _submit() {
    final title = _titleController.text.trim();
    final slug = _slugController.text.trim();
    final rawPriceText = _priceController.text.trim();
    final rawDripIntervalText = _dripIntervalController.text.trim();
    final priceAmountCents = rawPriceText.isEmpty
        ? null
        : parseSekInputToOre(rawPriceText);
    final dripIntervalDays = _dripEnabled
        ? _parsePositiveIntText(rawDripIntervalText)
        : null;
    if (title.isEmpty) {
      setState(() => _errorText = 'Titel krävs.');
      return;
    }
    if (slug.isEmpty) {
      setState(() => _errorText = 'Kursadress krävs.');
      return;
    }
    if (_selectedFamilyValue.isEmpty) {
      setState(() => _errorText = 'Välj en kursfamilj.');
      return;
    }
    if (rawPriceText.isNotEmpty &&
        (priceAmountCents == null || priceAmountCents < 0)) {
      setState(
        () => _errorText =
            'Pris måste vara ett tal ≥ 0 (t.ex. 490 eller 490.00).',
      );
      return;
    }
    if (_dripEnabled && (dripIntervalDays == null || dripIntervalDays <= 0)) {
      setState(
        () => _errorText = 'Antal dagar måste vara ett heltal större än 0.',
      );
      return;
    }

    Navigator.of(context).pop(
      _CourseCreateInput(
        title: title,
        slug: slug,
        courseGroupId: _selectedFamilyValue,
        priceAmountCents: priceAmountCents,
        dripEnabled: _dripEnabled,
        dripIntervalDays: dripIntervalDays,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Skapa ny kurs'),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: _titleController,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(labelText: 'Titel'),
            ),
            gap12,
            TextField(
              controller: _slugController,
              textInputAction: TextInputAction.next,
              decoration: const InputDecoration(labelText: 'Kursadress'),
            ),
            gap12,
            DropdownButtonFormField<String>(
              key: const ValueKey<String>('course_create_family_target'),
              isExpanded: true,
              initialValue: _selectedFamilyValue,
              decoration: const InputDecoration(labelText: 'Course Family'),
              selectedItemBuilder: (context) => [
                for (final family in widget.courseFamilies)
                  _dropdownValueLabel(family.name),
              ],
              items: [
                for (final family in widget.courseFamilies)
                  DropdownMenuItem<String>(
                    value: family.id,
                    child: Text(
                      family.name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: (value) {
                if (value == null) return;
                setState(() => _selectedFamilyValue = value);
              },
            ),
            gap8,
            Text(
              _selectedCourseFamily == null
                  ? 'Skapa en kursfamilj innan du skapar kurser.'
                  : 'Kursen placeras sist i ${_selectedCourseFamily!.name}.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            gap12,
            TextField(
              controller: _priceController,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              onSubmitted: (_) => _submit(),
              decoration: const InputDecoration(
                labelText: 'Pris (SEK)',
                helperText: 'Lämna tomt om kursen inte ska prissättas än.',
              ),
            ),
            gap16,
            _CourseDripConfigurationFields(
              dripEnabled: _dripEnabled,
              dripIntervalController: _dripIntervalController,
              onDripEnabledChanged: (value) {
                setState(() {
                  _dripEnabled = value;
                  _errorText = null;
                });
              },
            ),
            if (_errorText != null) ...[
              gap12,
              Text(
                _errorText!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Avbryt'),
        ),
        FilledButton(onPressed: _submit, child: const Text('Skapa kurs')),
      ],
    );
  }
}

class _CourseFamilyCreateDialog extends StatefulWidget {
  const _CourseFamilyCreateDialog();

  @override
  State<_CourseFamilyCreateDialog> createState() =>
      _CourseFamilyCreateDialogState();
}

class _CourseFamilyCreateDialogState extends State<_CourseFamilyCreateDialog> {
  late final TextEditingController _nameController;
  String? _errorText;

  @override
  void initState() {
    super.initState();
    _nameController = TextEditingController(text: _defaultCourseFamilyName);
  }

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  void _submit() {
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _errorText = 'Familjenamn krävs.');
      return;
    }
    Navigator.of(context).pop(name);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Skapa kursfamilj'),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: _nameController,
              autofocus: true,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _submit(),
              decoration: const InputDecoration(labelText: 'Familjenamn'),
            ),
            if (_errorText != null) ...[
              gap12,
              Text(
                _errorText!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Avbryt'),
        ),
        FilledButton(onPressed: _submit, child: const Text('Skapa familj')),
      ],
    );
  }
}

class _CourseFamilyRenameDialog extends StatefulWidget {
  const _CourseFamilyRenameDialog({required this.initialName});

  final String initialName;

  @override
  State<_CourseFamilyRenameDialog> createState() =>
      _CourseFamilyRenameDialogState();
}

class _CourseFamilyRenameDialogState extends State<_CourseFamilyRenameDialog> {
  late final TextEditingController _nameController;
  String? _errorText;

  @override
  void initState() {
    super.initState();
    _nameController = TextEditingController(text: widget.initialName);
  }

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  void _submit() {
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _errorText = 'Familjenamn krävs.');
      return;
    }
    Navigator.of(context).pop(name);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Byt namn på kursfamilj'),
      content: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: _nameController,
              autofocus: true,
              textInputAction: TextInputAction.done,
              onSubmitted: (_) => _submit(),
              decoration: const InputDecoration(labelText: 'Familjenamn'),
            ),
            if (_errorText != null) ...[
              gap12,
              Text(
                _errorText!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Avbryt'),
        ),
        FilledButton(onPressed: _submit, child: const Text('Spara namn')),
      ],
    );
  }
}

bool _isVideoMedia(StudioLessonMediaItem media) {
  return media.mediaType == 'video';
}

bool _requiresResolvedMediaRefreshForEditor(StudioLessonMediaItem media) {
  final mediaType = media.mediaType.trim().toLowerCase();
  return mediaType == 'image' || mediaType == 'video' || mediaType == 'audio';
}

@visibleForTesting
bool hasInsertReadyLessonMediaForEditor(StudioLessonMediaItem media) {
  if (media.lessonMediaId.trim().isEmpty) {
    return false;
  }
  return media.hasReadyResolvedMedia;
}

@visibleForTesting
bool hasPendingLessonMediaRefreshForEditor(StudioLessonMediaItem media) {
  final mediaAssetId = media.mediaAssetId?.trim();
  if (mediaAssetId == null || mediaAssetId.isEmpty) {
    return false;
  }
  final assetState = media.assetState;
  if (assetState == 'uploaded' || assetState == 'processing') {
    return true;
  }
  return assetState == 'ready' &&
      _requiresResolvedMediaRefreshForEditor(media) &&
      !media.hasReadyResolvedMedia;
}

enum _UploadKind { image, video, audio, pdf }

typedef CourseEditorWebFilePicker =
    Future<List<web_picker.WebPickedFile>?> Function({
      required List<String> allowedExtensions,
      required bool allowMultiple,
      String? accept,
    });

class CourseEditorScreen extends ConsumerStatefulWidget {
  final String? courseId;
  final StudioRepository? studioRepository;
  final CoursesRepository? coursesRepository;
  @visibleForTesting
  final CourseEditorWebFilePicker? webImagePicker;

  const CourseEditorScreen({
    super.key,
    this.courseId,
    this.studioRepository,
    this.coursesRepository,
    this.webImagePicker,
  });

  @override
  ConsumerState<CourseEditorScreen> createState() => _CourseEditorScreenState();
}

class _CourseEditorScreenState extends ConsumerState<CourseEditorScreen> {
  static const _uuid = Uuid();
  static const int _coverStatusMaxAttempts = 12;
  static const Duration _coverStatusTimeout = Duration(minutes: 2);
  static const String _lessonEditorTestId = 'lesson-editor';
  static const bool _lessonEditorWebTestIdsEnabled = bool.fromEnvironment(
    'AVELI_LESSON_EDITOR_WEB_TEST_IDS',
  );
  static const Duration _lessonEditorTestIdRetryDelay = Duration(
    milliseconds: 250,
  );
  static const int _lessonEditorTestIdMaxSyncAttempts = 40;
  bool _checking = true;
  bool _allowed = false;
  bool _bootstrapStarted = false;
  late final StudioRepository _studioRepo;
  List<CourseStudio> _courses = <CourseStudio>[];
  List<CourseFamilyStudio> _courseFamilies = <CourseFamilyStudio>[];
  String? _selectedCourseId;
  String? _managedCourseFamilyId;

  List<LessonStudio> _lessons = <LessonStudio>[];
  String? _selectedLessonId;
  String? _selectedExerciseId;
  final Map<String, List<StudioLessonExercise>> _lessonExercisesByLessonId =
      <String, List<StudioLessonExercise>>{};
  TreeBuildResult? _treeBuildResult;
  final Map<String, CourseEditorExpansionState> _lessonExpansionByCourseId =
      <String, CourseEditorExpansionState>{};
  bool _suppressLessonExpansionSync = false;
  bool _lessonsLoading = false;

  List<StudioLessonMediaItem> _lessonMedia = <StudioLessonMediaItem>[];
  String? _lessonMediaLessonId;
  final Set<String> _lessonMediaOrientationUpdating = <String>{};
  List<StudioExerciseMediaItem> _exerciseMedia = <StudioExerciseMediaItem>[];
  String? _exerciseMediaExerciseId;
  bool _mediaLoading = false;
  String? _mediaStatus;
  String? _lessonsLoadError;
  String? _mediaLoadError;
  bool _downloadingMedia = false;
  String? _downloadStatus;
  bool _suppressNextMediaPreview = false;
  bool _lessonActionBusy = false;
  static const Duration _lessonMediaPollInterval = Duration(seconds: 5);
  Timer? _lessonMediaPollTimer;
  Timer? _lessonReorderDebounceTimer;
  bool _lessonMediaPollInFlight = false;
  final Set<String> _lessonMediaReadyTraceObserved = <String>{};
  SemanticsHandle? _lessonEditorSemanticsHandle;
  Timer? _lessonEditorTestIdRetryTimer;
  int _lessonEditorTestIdSyncAttempts = 0;
  bool _lessonEditorTestIdSyncScheduled = false;

  final ScrollController _panelScrollController = ScrollController();
  final TextEditingController _lessonTitleCtrl = TextEditingController();
  final FocusNode _lessonTitleFocusNode = FocusNode();
  final LessonDocumentEditorController _lessonEditorController =
      LessonDocumentEditorController();
  final LessonEditorFrameTimingObserver _lessonEditorFrameTimingObserver =
      LessonEditorFrameTimingObserver();
  final LessonEditorRuntimeTimelineCollector
  _lessonEditorRuntimeTimelineCollector =
      LessonEditorRuntimeTimelineCollector();
  static const Duration _lessonPreviewHydrationTimeout = Duration(seconds: 5);
  late final LessonMediaPreviewHydrationController _previewHydrationController;
  String? _dismissedPreviewHydrationSignature;
  _LessonEditorBootPhase _lessonEditorBootPhase =
      _LessonEditorBootPhase.booting;
  String? _documentReadyLessonId;
  int? _documentReadyRequestId;
  int _lessonEditorSessionResetKey = 0;
  bool _lessonPreviewMode = false;
  LessonDocumentReadingMode _lessonPreviewReadingMode =
      LessonDocumentReadingMode.glass;
  bool _lessonPreviewLoading = false;
  bool _lessonContentSaving = false;
  String _lastSavedLessonTitle = '';
  int _lessonTitleEditRevision = 0;
  LessonDocument _lessonDocument = LessonDocument.empty();
  int? _lessonDocumentInsertionIndex;
  LessonDocument _lastSavedLessonDocument = LessonDocument.empty();
  String? _lastSavedLessonContentEtag;
  LessonViewSurface? _lessonPreviewSurface;
  String? _lessonPreviewError;
  String? _lessonContentHydratedLessonId;
  String? _lessonContentLoadError;
  String? _lastLessonEditorBuildLifecycleSignature;
  String? _lastLessonEditorHostLifecycleSignature;
  int _courseEditorBuildCount = 0;
  int _lessonEditorHostBuildCount = 0;

  bool get _hasActiveLessonEditorTarget => _selectedEditorTargetId != null;

  bool get _lessonDocumentDirty =>
      _hasActiveLessonEditorTarget && _lessonEditorController.dirty;

  bool get _lessonTitleDirty =>
      _hasActiveLessonEditorTarget &&
      _lessonTitleCtrl.text.trim() != _lastSavedLessonTitle;

  bool get _lessonContentDirty => _lessonDocumentDirty || _lessonTitleDirty;

  bool get _lessonTitleInteractionActive {
    final composing = _lessonTitleCtrl.value.composing;
    return _lessonTitleFocusNode.hasFocus ||
        (composing.isValid && !composing.isCollapsed);
  }

  final TextEditingController _courseTitleCtrl = TextEditingController();
  final TextEditingController _courseSlugCtrl = TextEditingController();
  final TextEditingController _courseDescriptionCtrl = TextEditingController();
  final TextEditingController _coursePriceCtrl = TextEditingController();
  final TextEditingController _courseDripIntervalCtrl = TextEditingController();
  final Map<String, TextEditingController> _courseCustomScheduleCtrls =
      <String, TextEditingController>{};
  DripAuthoringMode _courseDripMode = DripAuthoringMode.noDripImmediateAccess;
  DripAuthoringMode? _courseCustomTimelineEntrySourceMode;
  bool _courseScheduleLocked = false;

  bool _courseMetaLoading = false;
  bool _savingCourseMeta = false;
  bool _savingCoursePublicContent = false;
  bool _savingCourseDripAuthoring = false;
  bool _creatingCourse = false;
  bool _creatingCourseFamily = false;
  bool _publishingCourse = false;
  bool _publishJustSucceeded = false;
  bool _updatingCourseFamily = false;
  bool _specialOfferPackageDescriptionNeedsUpdate = false;
  String? _courseCoverPath;
  bool _updatingCourseCover = false;
  String? _coverPipelineMediaId;
  String? _coverPipelineState;
  String? _coverPipelineError;
  int _coverPollAttempts = 0;
  DateTime? _coverPollStartedAt;
  int _coverPollRequestId = 0;
  int _coverActionRequestId = 0;
  String? _coverActionCourseId;
  Timer? _coverPollTimer;
  Timer? _publishSuccessSnackGuardTimer;
  String? _lastCourseCoverRenderSignature;

  ProviderSubscription<List<UploadJob>>? _uploadSubscription;
  final Set<String> _lessonsNeedingRefresh = <String>{};
  int _courseMetaRequestId = 0;
  int _courseStructureMetaRequestId = 0;
  int _lessonsRequestId = 0;
  int _lessonMediaRequestId = 0;
  int _lessonContentRequestId = 0;
  int _lessonPreviewRequestId = 0;
  int _saveCourseRequestId = 0;
  int _saveCoursePublicContentRequestId = 0;
  int _saveCourseDripRequestId = 0;
  int _publishCourseRequestId = 0;

  String _debugLifecycleValue(Object? value) {
    if (value == null) return 'null';
    if (value is String) {
      final escaped = value
          .replaceAll('\\', r'\\')
          .replaceAll('\r', r'\r')
          .replaceAll('\n', r'\n')
          .replaceAll('\t', r'\t')
          .replaceAll(' ', '_');
      return escaped.isEmpty ? '<empty>' : escaped;
    }
    return value.toString();
  }

  int _lessonTextRunLength(List<LessonTextRun> runs) {
    var length = 0;
    for (final run in runs) {
      length += run.text.length;
    }
    return length;
  }

  int _lessonDocumentApproxPlainTextLength(LessonDocument document) {
    var length = 0;
    for (final block in document.blocks) {
      switch (block) {
        case LessonParagraphBlock(:final children):
          length += _lessonTextRunLength(children);
        case LessonHeadingBlock(:final children):
          length += _lessonTextRunLength(children);
        case LessonListBlock(:final items):
          for (final item in items) {
            length += _lessonTextRunLength(item.children);
          }
        case LessonCtaBlock(:final label, :final targetUrl):
          length += label.length + targetUrl.length;
        case LessonMediaBlock():
          break;
      }
    }
    return length;
  }

  Map<String, Object?> _courseEditorLifecycleFields({
    LessonDocument? comparisonDocument,
    String? reason,
  }) {
    final controllerDocument = _lessonEditorController.currentDocument;
    return <String, Object?>{
      if (reason != null) 'reason': reason,
      'mounted': mounted,
      'courseId': _selectedCourseId,
      'selectedLessonId': _selectedLessonId,
      'selectedExerciseId': _selectedExerciseId,
      'targetId': _selectedEditorTargetId,
      'documentReadyLessonId': _documentReadyLessonId,
      'rehydrationKey': _lessonEditorSessionResetKey,
      'editorSessionResetKey': _lessonEditorSessionResetKey,
      'lessonContentRequestId': _lessonContentRequestId,
      'lessonContentHydratedLessonId': _lessonContentHydratedLessonId,
      'bootPhase': _lessonEditorBootPhase.name,
      'dirty': _lessonContentDirty,
      'controllerDirty': _lessonEditorController.dirty,
      'documentDirty': _lessonDocumentDirty,
      'titleDirty': _lessonTitleDirty,
      'controllerIdentity': identityHashCode(_lessonEditorController),
      'parentDocumentIdentity': identityHashCode(_lessonDocument),
      'parentBlockCount': _lessonDocument.blocks.length,
      'parentTextLength': _lessonDocumentApproxPlainTextLength(_lessonDocument),
      'lastSavedBlockCount': _lastSavedLessonDocument.blocks.length,
      'lastSavedTextLength': _lessonDocumentApproxPlainTextLength(
        _lastSavedLessonDocument,
      ),
      'controllerBlockCount': controllerDocument?.blocks.length,
      'controllerTextLength': controllerDocument == null
          ? null
          : _lessonDocumentApproxPlainTextLength(controllerDocument),
      'comparisonBlockCount': comparisonDocument?.blocks.length,
      'comparisonTextLength': comparisonDocument == null
          ? null
          : _lessonDocumentApproxPlainTextLength(comparisonDocument),
    };
  }

  void _emitCourseEditorTrace(String event, Map<String, Object?> fields) {
    emitLessonEditorTrace(
      eventName: event,
      phase: _courseEditorTracePhase(event),
      owner: 'course_editor_screen',
      data: fields,
    );
  }

  String _courseEditorTracePhase(String event) {
    if (event.contains('.build')) return 'widget_build';
    if (event.contains('initState')) return 'init';
    if (event.contains('didUpdateWidget')) return 'widget_update';
    if (event.contains('dispose')) return 'dispose';
    if (event.contains('selected_')) return 'selection_change';
    if (event.contains('reset_lesson_editor_boot_values')) {
      return 'editor_reset';
    }
    if (event.contains('boot_selected') ||
        event.contains('finish_lesson_document_boot')) {
      return 'editor_boot';
    }
    if (event.contains('save') || event.contains('maybeSave')) {
      return 'save_lifecycle';
    }
    if (event.contains('media') || event.contains('upload_queue')) {
      return 'media_update';
    }
    if (event.contains('lesson_title')) return 'title_edit';
    return 'lifecycle';
  }

  void _debugPrintCourseEditorLifecycle(
    String event,
    Map<String, Object?> fields,
  ) {
    final details = fields.entries
        .map((entry) => '${entry.key}=${_debugLifecycleValue(entry.value)}')
        .join(' ');
    debugPrint('[AveliEditorLifecycle] event=$event $details');
  }

  void _logCourseEditorLifecycle(String event, Map<String, Object?> fields) {
    _emitCourseEditorTrace(event, fields);
    if (!kDebugMode) return;
    _debugPrintCourseEditorLifecycle(event, fields);
  }

  void _logCourseEditorBuildLifecycle(String stage) {
    _courseEditorBuildCount += 1;
    final controllerDocument = _lessonEditorController.currentDocument;
    final fields = <String, Object?>{
      'stage': stage,
      'buildCount': _courseEditorBuildCount,
      ..._courseEditorLifecycleFields(),
    };
    _emitCourseEditorTrace('course_editor.build', fields);
    if (!kDebugMode) return;
    final signature = <Object?>[
      stage,
      _checking,
      _allowed,
      _selectedCourseId,
      _selectedLessonId,
      _selectedExerciseId,
      _documentReadyLessonId,
      _documentReadyRequestId,
      _lessonContentRequestId,
      _lessonContentHydratedLessonId,
      _lessonEditorBootPhase.name,
      _lessonContentDirty,
      _lessonEditorController.dirty,
      _lessonDocument.blocks.length,
      _lessonDocumentApproxPlainTextLength(_lessonDocument),
      controllerDocument?.blocks.length,
      controllerDocument == null
          ? null
          : _lessonDocumentApproxPlainTextLength(controllerDocument),
    ].join('|');
    if (_lastLessonEditorBuildLifecycleSignature == signature) {
      return;
    }
    _lastLessonEditorBuildLifecycleSignature = signature;
    _debugPrintCourseEditorLifecycle('course_editor.build', fields);
  }

  void _logLessonEditorHostLifecycle({
    required String editorTargetId,
    required bool enabled,
  }) {
    _lessonEditorHostBuildCount += 1;
    final controllerDocument = _lessonEditorController.currentDocument;
    final fields = <String, Object?>{
      'hostLessonId': editorTargetId,
      'hostEnabled': enabled,
      'hostBuildCount': _lessonEditorHostBuildCount,
      'documentReadyGateOpen': enabled,
      ..._courseEditorLifecycleFields(),
    };
    _emitCourseEditorTrace('course_editor.lesson_editor_host.build', fields);
    if (!kDebugMode) return;
    final signature = <Object?>[
      editorTargetId,
      enabled,
      _documentReadyRequestId,
      _lessonContentRequestId,
      _lessonContentDirty,
      _lessonEditorController.dirty,
      identityHashCode(_lessonDocument),
      _lessonDocument.blocks.length,
      _lessonDocumentApproxPlainTextLength(_lessonDocument),
      controllerDocument?.blocks.length,
      controllerDocument == null
          ? null
          : _lessonDocumentApproxPlainTextLength(controllerDocument),
    ].join('|');
    if (_lastLessonEditorHostLifecycleSignature == signature) {
      return;
    }
    _lastLessonEditorHostLifecycleSignature = signature;
    _debugPrintCourseEditorLifecycle(
      'course_editor.lesson_editor_host.build',
      fields,
    );
  }

  void _updateLessonEditorRuntimeObservers({
    required BuildContext context,
    required String editorTargetId,
    required bool enabled,
  }) {
    final normalizedTargetId = editorTargetId.trim();
    if (!enabled || normalizedTargetId.isEmpty) {
      _lessonEditorFrameTimingObserver.stop(reason: 'editor_host_inactive');
      _lessonEditorRuntimeTimelineCollector.stop(
        reason: 'editor_host_inactive',
      );
      return;
    }
    final frameBudget = LessonEditorFrameBudget.fromRefreshRate(
      _lessonEditorDisplayRefreshRate(context),
    );
    final editorSessionKey =
        'course:${_selectedCourseId ?? 'none'}|'
        'target:$normalizedTargetId|'
        'reset:$_lessonEditorSessionResetKey';
    if (_lessonEditorRuntimeTimelineCollector.activeTimelineSessionId !=
        editorSessionKey) {
      _lessonEditorFrameTimingObserver.stop(
        reason: 'editor_frame_timing_session_changed',
      );
    }
    _lessonEditorRuntimeTimelineCollector.start(
      timelineSessionId: editorSessionKey,
      lessonId: normalizedTargetId,
      exerciseId: _selectedExerciseId,
      courseId: _selectedCourseId,
    );
    _lessonEditorFrameTimingObserver.start(
      editorSessionKey: editorSessionKey,
      lessonId: normalizedTargetId,
      courseId: _selectedCourseId,
      frameBudgetUs: frameBudget.frameBudgetUs,
      budgetSource: frameBudget.budgetSource,
    );
  }

  double? _lessonEditorDisplayRefreshRate(BuildContext context) {
    try {
      return View.maybeOf(context)?.display.refreshRate;
    } catch (_) {
      return null;
    }
  }

  void _showFriendlyErrorSnack(
    String prefix,
    Object error, [
    StackTrace? stackTrace,
  ]) {
    if (!mounted || !context.mounted) return;
    if (_publishJustSucceeded && prefix != 'Kunde inte publicera kurs') {
      return;
    }
    final failure = AppFailure.from(error, stackTrace);
    final detail = failure.message.trim();
    final message = detail.isEmpty ? prefix : '$prefix: $detail';
    showSnack(context, message);
  }

  void _showSafeRemovalErrorSnack(
    String prefix,
    Object error, [
    StackTrace? stackTrace,
  ]) {
    if (!mounted || !context.mounted) return;
    final safeRemovalMessage = _safeRemovalBlockedMessage(error);
    if (safeRemovalMessage != null) {
      showSnack(context, '$prefix: $safeRemovalMessage');
      return;
    }
    _showFriendlyErrorSnack(prefix, error, stackTrace);
  }

  String? _safeRemovalBlockedMessage(Object error) {
    if (error is! DioException || error.response?.statusCode != 409) {
      return null;
    }
    final data = error.response?.data;
    if (data is! Map) {
      return null;
    }
    if (safeString(data, 'code') != _studioCorrectionRemoveBlockedCode) {
      return null;
    }
    final backendMessage = safeString(data, 'message');
    if (backendMessage != null) {
      return backendMessage;
    }
    final reasonCode = safeString(data, 'reason_code');
    if (reasonCode != null) {
      return _studioCorrectionRemoveBlockedMessages[reasonCode] ??
          _studioCorrectionRemoveFallbackMessage;
    }
    return _studioCorrectionRemoveFallbackMessage;
  }

  Future<T> _runWithSpecialOfferDependencyConfirmation<T>(
    _SpecialOfferDependencyOperation<T> operation,
  ) async {
    try {
      return await operation();
    } on DioException catch (error) {
      final challenge = _SpecialOfferCourseDependencyChallenge.fromError(error);
      if (challenge == null) {
        rethrow;
      }
      final confirmationHash = await _showSpecialOfferDependencyConfirmation(
        challenge,
      );
      if (confirmationHash == null) {
        throw const _SpecialOfferDependencyCanceled();
      }
      final result = await operation(confirmationHash: confirmationHash);
      _markSpecialOfferPackageDescriptionNeedsUpdate();
      return result;
    }
  }

  Future<String?> _showSpecialOfferDependencyConfirmation(
    _SpecialOfferCourseDependencyChallenge challenge,
  ) async {
    if (!mounted || !context.mounted) {
      return null;
    }
    final offerText = challenge.offerLabels.isEmpty
        ? null
        : challenge.offerLabels.join(', ');
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Specialerbjudande påverkas'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('Den här kursen ingår i ett aktivt specialerbjudande.'),
            const SizedBox(height: 12),
            const Text(
              'Innehållet har ändrats sedan det genererades. Du kan '
              'generera om det om du vill.',
            ),
            if (offerText != null) ...[
              const SizedBox(height: 12),
              Text(offerText),
            ],
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          GradientButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Spara ändå'),
          ),
        ],
      ),
    );
    return confirmed == true ? challenge.planHash : null;
  }

  void _markSpecialOfferPackageDescriptionNeedsUpdate() {
    if (!mounted) {
      return;
    }
    setState(() => _specialOfferPackageDescriptionNeedsUpdate = true);
  }

  Widget _buildSpecialOfferPackageDescriptionUpdateBanner(
    BuildContext context,
  ) {
    final theme = Theme.of(context);
    return Container(
      key: const ValueKey<String>(
        'special-offer-package-description-update-banner',
      ),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: theme.colorScheme.errorContainer.withValues(alpha: 0.55),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: theme.colorScheme.error.withValues(alpha: 0.35),
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            Icons.warning_amber_outlined,
            color: theme.colorScheme.onErrorContainer,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              'Paketbeskrivningen behöver uppdateras.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onErrorContainer,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }

  void _guardPublishSuccessSnack() {
    _publishSuccessSnackGuardTimer?.cancel();
    _publishJustSucceeded = true;
    _publishSuccessSnackGuardTimer = Timer(const Duration(seconds: 2), () {
      _publishJustSucceeded = false;
      _publishSuccessSnackGuardTimer = null;
    });
  }

  bool get _courseScheduleControlsDisabled =>
      _lessonPreviewMode || _courseScheduleLocked || _savingCourseDripAuthoring;

  bool get _courseHasLessonsForCustomSchedule => _lessons.isNotEmpty;

  bool get _isExerciseEditorTarget => _selectedExerciseId != null;

  String? get _selectedEditorTargetId =>
      _selectedExerciseId ?? _selectedLessonId;

  _StudioEditorTargetKind get _selectedEditorTargetKind =>
      _isExerciseEditorTarget
      ? _StudioEditorTargetKind.exercise
      : _StudioEditorTargetKind.lesson;

  CourseEditorReconciliationTarget? get _selectedReconciliationTarget {
    final lessonId = _selectedLessonId;
    final exerciseId = _selectedExerciseId;
    if (exerciseId != null && lessonId != null) {
      return CourseEditorReconciliationTarget.exercise(
        id: exerciseId,
        parentLessonId: lessonId,
      );
    }
    if (lessonId != null) {
      return CourseEditorReconciliationTarget.lesson(lessonId);
    }
    return null;
  }

  int? get _activeBodyEditRevision {
    if (!_isSelectedLessonDocumentReady()) return null;
    try {
      return _lessonEditorController.snapshotForSave().revision;
    } on StateError {
      return null;
    }
  }

  CourseEditorStructureRequestToken _captureStructureRequestToken({
    required int requestGeneration,
    required String courseId,
  }) {
    return CourseEditorStructureRequestToken(
      requestGeneration: requestGeneration,
      courseId: courseId,
      target: _selectedReconciliationTarget,
      editorSessionKey: _lessonEditorSessionResetKey,
      contentRequestGeneration: _lessonContentRequestId,
      titleEditRevision: _lessonTitleEditRevision,
      bodyEditRevision: _activeBodyEditRevision,
      targetWasReady: _isSelectedLessonDocumentReady(),
    );
  }

  bool _structureContainsTarget(
    CourseEditorReconciliationTarget? target,
    List<LessonStudio> lessons,
    Map<String, List<StudioLessonExercise>> exercisesByLesson,
  ) {
    if (target == null) return true;
    switch (target.kind) {
      case CourseEditorReconciliationTargetKind.lesson:
        return _lessonById(target.id, lessons) != null;
      case CourseEditorReconciliationTargetKind.exercise:
        return exercisesByLesson[target.parentLessonId]?.any(
              (exercise) => exercise.id == target.id,
            ) ==
            true;
    }
  }

  CourseEditorStructureReconciliationDecision _structureDecisionForResponse({
    required CourseEditorStructureRequestToken request,
    required List<LessonStudio> lessons,
    required Map<String, List<StudioLessonExercise>> exercisesByLesson,
  }) {
    return decideCourseEditorStructureReconciliation(
      request: request,
      current: CourseEditorCurrentReconciliationState(
        requestGeneration: _lessonsRequestId,
        courseId: _selectedCourseId,
        target: _selectedReconciliationTarget,
        editorSessionKey: _lessonEditorSessionResetKey,
        contentRequestGeneration: _lessonContentRequestId,
        titleEditRevision: _lessonTitleEditRevision,
        bodyEditRevision: _activeBodyEditRevision,
        targetIsReady: _isSelectedLessonDocumentReady(),
        targetIsPresent: _structureContainsTarget(
          _selectedReconciliationTarget,
          lessons,
          exercisesByLesson,
        ),
        localEditorDirty: _lessonContentDirty,
        titleInteractionActive: _lessonTitleInteractionActive,
      ),
    );
  }

  void _logStructureReconciliationDecision({
    required CourseEditorStructureRequestToken request,
    required CourseEditorStructureReconciliationDecision decision,
    required bool bootRequested,
  }) {
    _logCourseEditorLifecycle(
      'course_editor.structure_reconciliation_decided',
      <String, Object?>{
        'request_id': request.requestGeneration,
        'request_course_id': request.courseId,
        'request_target_type': request.target?.kind.name,
        'request_target_id': request.target?.id,
        'request_editor_session_key': request.editorSessionKey,
        'request_content_generation': request.contentRequestGeneration,
        'request_title_revision': request.titleEditRevision,
        'request_body_revision': request.bodyEditRevision,
        'current_title_revision': _lessonTitleEditRevision,
        'current_body_revision': _activeBodyEditRevision,
        'title_interaction_active': _lessonTitleInteractionActive,
        'reconciliation_decision': decision.name,
        'boot_reset_requested': bootRequested,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  void _bumpLessonEditorSessionResetKey() {
    _lessonEditorSessionResetKey += 1;
  }

  bool get _courseScheduleSaveDisabled =>
      _courseScheduleControlsDisabled ||
      (_courseDripMode == DripAuthoringMode.customLessonOffsets &&
          !_courseHasLessonsForCustomSchedule);

  String get _customScheduleLessonDependencyMessage =>
      'Lägg till minst en lektion för att använda anpassat schema.';

  List<DripAuthoringMode> _availableCourseDripModes() {
    final modes = <DripAuthoringMode>[
      DripAuthoringMode.noDripImmediateAccess,
      DripAuthoringMode.legacyUniformDrip,
    ];
    if (_courseHasLessonsForCustomSchedule ||
        _courseDripMode == DripAuthoringMode.customLessonOffsets) {
      modes.add(DripAuthoringMode.customLessonOffsets);
    }
    return modes;
  }

  bool _isStaleRequest({
    required int requestId,
    required int currentId,
    String? courseId,
    String? lessonId,
    String? exerciseId,
  }) {
    if (requestId != currentId) return true;
    if (courseId != null && courseId != _selectedCourseId) return true;
    if (lessonId != null && lessonId != _selectedLessonId) return true;
    if (exerciseId != null && exerciseId != _selectedExerciseId) return true;
    return false;
  }

  void _setSelectedLessonId(String? lessonId) {
    if (_selectedLessonId == lessonId) return;
    final previousLessonId = _selectedLessonId;
    final previousExerciseId = _selectedExerciseId;
    _selectedLessonId = lessonId;
    _selectedExerciseId = null;
    _lessonPreviewMode = false;
    _bumpLessonEditorSessionResetKey();
    _logCourseEditorLifecycle(
      'course_editor.selected_lesson_change',
      <String, Object?>{
        'previousLessonId': previousLessonId,
        'nextLessonId': lessonId,
        'previousExerciseId': previousExerciseId,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  void _setSelectedExerciseId(String? exerciseId) {
    if (_selectedExerciseId == exerciseId) return;
    final previousExerciseId = _selectedExerciseId;
    _selectedExerciseId = exerciseId;
    _lessonPreviewMode = false;
    _bumpLessonEditorSessionResetKey();
    _logCourseEditorLifecycle(
      'course_editor.selected_exercise_change',
      <String, Object?>{
        'previousExerciseId': previousExerciseId,
        'nextExerciseId': exerciseId,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  void _ensureLessonEditorWebTestIdSupport() {
    if (!kIsWeb || !_lessonEditorWebTestIdsEnabled) return;
    _lessonEditorSemanticsHandle ??= SemanticsBinding.instance
        .ensureSemantics();
    _scheduleLessonEditorTestIdSync(resetAttempts: true);
  }

  void _scheduleLessonEditorTestIdSync({bool resetAttempts = false}) {
    if (!kIsWeb ||
        !_lessonEditorWebTestIdsEnabled ||
        _lessonEditorTestIdSyncScheduled) {
      return;
    }
    if (resetAttempts) {
      _lessonEditorTestIdSyncAttempts = 0;
      _lessonEditorTestIdRetryTimer?.cancel();
      _lessonEditorTestIdRetryTimer = null;
    }
    _lessonEditorTestIdSyncScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _lessonEditorTestIdSyncScheduled = false;
      if (!mounted) return;
      final synced = _syncLessonEditorTestId();
      if (synced ||
          _lessonEditorTestIdSyncAttempts >=
              _lessonEditorTestIdMaxSyncAttempts) {
        return;
      }
      _lessonEditorTestIdRetryTimer?.cancel();
      _lessonEditorTestIdRetryTimer = Timer(_lessonEditorTestIdRetryDelay, () {
        if (!mounted) return;
        _scheduleLessonEditorTestIdSync();
      });
    });
  }

  bool _syncLessonEditorTestId() {
    if (!kIsWeb || !_lessonEditorWebTestIdsEnabled) return false;
    _lessonEditorTestIdSyncAttempts += 1;
    return lesson_editor_test_id_dom.syncLessonEditorTestId(
      testId: _lessonEditorTestId,
    );
  }

  Widget _wrapLessonEditorForWebTestIds(Widget child) {
    if (!_lessonEditorWebTestIdsEnabled) {
      return child;
    }
    return Semantics(identifier: _lessonEditorTestId, child: child);
  }

  void _resetLessonPreviewHydrationValues({bool bumpRevision = false}) {
    _previewHydrationController.reset(bumpRevision: bumpRevision);
    _dismissedPreviewHydrationSignature = null;
  }

  void _resetLessonEditorBootValues({
    required _LessonEditorBootPhase phase,
    bool bumpHydrationRevision = false,
    String? errorMessage,
    String reason = 'unspecified',
  }) {
    final previousDocument = _lessonDocument;
    final previousReadyLessonId = _documentReadyLessonId;
    final previousReadyRequestId = _documentReadyRequestId;
    final previousHydratedLessonId = _lessonContentHydratedLessonId;
    final previousEtag = _lastSavedLessonContentEtag;
    final previousDirty = _lessonContentDirty;
    _documentReadyLessonId = null;
    _documentReadyRequestId = null;
    _lessonContentHydratedLessonId = null;
    _lastSavedLessonContentEtag = null;
    _lessonDocument = LessonDocument.empty();
    _lessonDocumentInsertionIndex = null;
    _lessonContentLoadError = errorMessage;
    _resetLessonPreviewHydrationValues(bumpRevision: bumpHydrationRevision);
    _lessonPreviewRequestId += 1;
    _lessonPreviewMode = false;
    _lessonPreviewLoading = false;
    _lessonPreviewSurface = null;
    _lessonPreviewError = null;
    _lessonEditorBootPhase = phase;
    _logCourseEditorLifecycle(
      'course_editor.reset_lesson_editor_boot_values',
      <String, Object?>{
        'reason': reason,
        'phase': phase.name,
        'bumpHydrationRevision': bumpHydrationRevision,
        'errorMessagePresent': errorMessage != null,
        'previousReadyLessonId': previousReadyLessonId,
        'previousReadyRequestId': previousReadyRequestId,
        'previousHydratedLessonId': previousHydratedLessonId,
        'previousEtagPresent': previousEtag != null,
        'previousDirty': previousDirty,
        'previousParentDocumentIdentity': identityHashCode(previousDocument),
        'previousParentBlockCount': previousDocument.blocks.length,
        'previousParentTextLength': _lessonDocumentApproxPlainTextLength(
          previousDocument,
        ),
        'parentDocumentReplaced': !identical(previousDocument, _lessonDocument),
        ..._courseEditorLifecycleFields(reason: reason),
      },
    );
  }

  void _resetSelectedLessonState({bool bumpHydrationRevision = false}) {
    _stopLessonMediaPolling();
    _lessonContentRequestId += 1;
    _lessonMediaRequestId += 1;
    _setSelectedLessonId(null);
    _setSelectedExerciseId(null);
    _lessonPreviewReadingMode = LessonDocumentReadingMode.glass;
    _lessonMedia = <StudioLessonMediaItem>[];
    _lessonMediaLessonId = null;
    _exerciseMedia = <StudioExerciseMediaItem>[];
    _exerciseMediaExerciseId = null;
    _lessonExercisesByLessonId.clear();
    _syncTreeBuildResultFromRawHierarchy();
    _mediaLoading = false;
    _mediaLoadError = null;
    _mediaStatus = null;
    _downloadStatus = null;
    _downloadingMedia = false;
    _suppressNextMediaPreview = false;
    _lastSavedLessonTitle = '';
    _lastSavedLessonDocument = LessonDocument.empty();
    _resetLessonEditorBootValues(
      phase: _LessonEditorBootPhase.booting,
      bumpHydrationRevision: bumpHydrationRevision,
      reason: 'reset_selected_lesson_state',
    );
    _setLessonTitleFieldValue('');
  }

  void _syncTreeBuildResultFromRawHierarchy() {
    final courseId = _selectedCourseId;
    if (courseId == null || courseId.isEmpty) {
      _treeBuildResult = null;
      return;
    }
    final result = LessonEditorTreeBuilder.build(
      courseId: courseId,
      lessons: _lessons,
      exercisesByLessonId: _lessonExercisesByLessonId,
    );
    _treeBuildResult = result;
    if (!_suppressLessonExpansionSync) {
      _syncLessonExpansionStateForTree(result.tree);
    }
  }

  CourseEditorExpansionState get _currentLessonExpansionState {
    final courseId = _selectedCourseId;
    if (courseId == null || courseId.isEmpty) {
      return const CourseEditorExpansionState.collapsed();
    }
    return _lessonExpansionByCourseId[courseId] ??
        const CourseEditorExpansionState.collapsed();
  }

  CourseEditorExpansionState _expandedLessonStateForTree(
    CourseEditorTree tree,
  ) {
    return CourseEditorExpansionState(
      expandedLessonKeys: [for (final lesson in tree.lessons) lesson.stableKey],
    );
  }

  void _syncLessonExpansionStateForTree(CourseEditorTree tree) {
    final existing = _lessonExpansionByCourseId[tree.courseId];
    _lessonExpansionByCourseId[tree.courseId] = existing == null
        ? _expandedLessonStateForTree(tree)
        : existing.prune(tree);
  }

  void _storeCurrentLessonExpansionState(CourseEditorExpansionState state) {
    final courseId = _selectedCourseId;
    if (courseId == null || courseId.isEmpty) return;
    final tree = _treeBuildResult?.tree;
    _lessonExpansionByCourseId[courseId] = tree == null
        ? state
        : state.prune(tree);
  }

  void _expandLessonById(String lessonId) {
    _storeCurrentLessonExpansionState(
      _currentLessonExpansionState.expandLesson(lessonId),
    );
  }

  void _toggleLessonExpansion(CourseEditorLessonRow lesson) {
    if (lesson.exerciseCount == 0) return;
    setState(() {
      _storeCurrentLessonExpansionState(
        _currentLessonExpansionState.toggleLessonKey(lesson.stableKey),
      );
    });
  }

  void _expandAllLessons() {
    final tree = _treeBuildResult?.tree;
    if (tree == null) return;
    setState(() {
      _storeCurrentLessonExpansionState(_expandedLessonStateForTree(tree));
    });
  }

  void _collapseAllLessons() {
    final tree = _treeBuildResult?.tree;
    if (tree == null) return;
    setState(() {
      _storeCurrentLessonExpansionState(
        const CourseEditorExpansionState.collapsed(),
      );
    });
  }

  void _prepareCourseBoundarySelection({
    required String? courseId,
    String? managedCourseFamilyId,
  }) {
    final normalizedCourseId = courseId?.trim();
    final normalizedManagedCourseFamilyId = managedCourseFamilyId?.trim();
    final nextCourseId =
        normalizedCourseId == null || normalizedCourseId.isEmpty
        ? null
        : normalizedCourseId;
    final preferredManagedCourseFamilyId =
        normalizedManagedCourseFamilyId != null &&
            normalizedManagedCourseFamilyId.isNotEmpty
        ? normalizedManagedCourseFamilyId
        : _courseById(nextCourseId)?.courseGroupId ?? _managedCourseFamilyId;
    _selectedCourseId = nextCourseId;
    _managedCourseFamilyId = _courseFamilyManagementTarget(
      selectedCourseId: nextCourseId,
      currentValue: preferredManagedCourseFamilyId,
      courses: _courses,
      courseFamilies: _courseFamilies,
    );
    _courseMetaLoading = nextCourseId != null;
    _lessonsLoading = nextCourseId != null;
    _lessonsLoadError = null;
    _suppressLessonExpansionSync = true;
    try {
      _resetSelectedLessonState(bumpHydrationRevision: true);
    } finally {
      _suppressLessonExpansionSync = false;
    }
  }

  Future<void> _awaitBootShellFrame() {
    final completer = Completer<void>();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      Future<void>.delayed(const Duration(milliseconds: 1), () {
        if (!completer.isCompleted) {
          completer.complete();
        }
      });
    });
    return completer.future;
  }

  Future<Map<String, List<StudioLessonExercise>>> _loadExercisesForLessons(
    List<LessonStudio> lessons,
  ) async {
    final result = <String, List<StudioLessonExercise>>{};
    for (final lesson in lessons) {
      final exercises = await _studioRepo.listLessonExercises(lesson.id);
      result[lesson.id] = _sortExercisesByPosition(exercises);
    }
    return result;
  }

  List<StudioLessonExercise> _sortExercisesByPosition(
    Iterable<StudioLessonExercise> exercises,
  ) {
    final sorted = exercises.toList(growable: false)
      ..sort((a, b) {
        final position = a.position.compareTo(b.position);
        if (position != 0) return position;
        return a.exerciseTitle.compareTo(b.exerciseTitle);
      });
    return sorted;
  }

  List<StudioLessonExercise> _exercisesForLesson(String? lessonId) {
    if (lessonId == null) return const <StudioLessonExercise>[];
    return _lessonExercisesByLessonId[lessonId] ??
        const <StudioLessonExercise>[];
  }

  StudioLessonExercise? _exerciseById(String? exerciseId) {
    if (exerciseId == null) return null;
    for (final exercises in _lessonExercisesByLessonId.values) {
      for (final exercise in exercises) {
        if (exercise.id == exerciseId) return exercise;
      }
    }
    return null;
  }

  _EditorDocumentToken? _captureEditorToken() {
    final selectedTargetId = _selectedEditorTargetId;
    final targetId = _documentReadyLessonId;
    final contentRequestId = _documentReadyRequestId;
    if (targetId == null ||
        selectedTargetId == null ||
        contentRequestId == null) {
      return null;
    }
    return _EditorDocumentToken(
      targetId: targetId,
      selectedTargetId: selectedTargetId,
      contentRequestId: contentRequestId,
    );
  }

  bool _isEditorTokenValid(_EditorDocumentToken? token) {
    if (token == null) return false;
    return token.targetId == _documentReadyLessonId &&
        token.selectedTargetId == _selectedEditorTargetId &&
        token.contentRequestId == _documentReadyRequestId &&
        token.contentRequestId == _lessonContentRequestId &&
        _lessonContentLoadError == null;
  }

  void _handleLessonDocumentDirtyChanged(bool dirty) {
    final nextDirty = _lessonContentDirty;
    _logCourseEditorLifecycle(
      'course_editor.lesson_document_dirty_changed.enter',
      <String, Object?>{
        'editorDirty': dirty,
        'titleDirty': _lessonTitleDirty,
        'nextDirty': nextDirty,
        'selectedDocumentReady': _isSelectedLessonDocumentReady(),
        ..._courseEditorLifecycleFields(),
      },
    );
    if (!_isSelectedLessonDocumentReady()) {
      return;
    }
    if (!mounted) return;
    setState(() {});
    _logCourseEditorLifecycle(
      'course_editor.lesson_document_dirty_changed.applied',
      <String, Object?>{
        'editorDirty': dirty,
        'titleDirty': _lessonTitleDirty,
        'nextDirty': _lessonContentDirty,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  bool _requireEditModeForMutation() {
    if (!_lessonPreviewMode) {
      return true;
    }
    if (mounted && context.mounted) {
      showSnack(context, 'Växla till Redigera för att ändra innehåll.');
    }
    return false;
  }

  bool _isSelectedLessonDocumentReady() {
    final selectedTargetId = _selectedEditorTargetId;
    final documentReadyRequestId = _documentReadyRequestId;
    final contentEtag = _lastSavedLessonContentEtag;
    if (selectedTargetId == null || documentReadyRequestId == null) {
      return false;
    }
    if (contentEtag == null || contentEtag.trim().isEmpty) {
      return false;
    }
    return _documentReadyLessonId == selectedTargetId &&
        _lessonContentHydratedLessonId == selectedTargetId &&
        _lessonContentLoadError == null &&
        documentReadyRequestId == _lessonContentRequestId;
  }

  Future<void> _setLessonPreviewMode(bool enabled) async {
    if (enabled && _isExerciseEditorTarget) {
      if (mounted && context.mounted) {
        showSnack(context, 'Exercise preview is not available yet.');
      }
      return;
    }
    if (!enabled) {
      _lessonPreviewRequestId += 1;
      if (!mounted) {
        _lessonPreviewMode = false;
        _lessonPreviewLoading = false;
        _lessonPreviewSurface = null;
        _lessonPreviewError = null;
        return;
      }
      setState(() {
        _lessonPreviewMode = false;
        _lessonPreviewLoading = false;
        _lessonPreviewSurface = null;
        _lessonPreviewError = null;
      });
      return;
    }

    if (!_isSelectedLessonDocumentReady()) {
      return;
    }
    final lessonId = _selectedLessonId;
    if (lessonId == null) {
      return;
    }
    if (_lessonContentSaving) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Vänta tills lektionen har sparats innan du förhandsgranskar.',
        );
      }
      return;
    }
    if (_savingCourseMeta) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Vänta tills kursinformationen har sparats innan du förhandsgranskar.',
        );
      }
      return;
    }
    if (_lessonActionBusy) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Vänta tills lektionen har uppdaterats innan du förhandsgranskar.',
        );
      }
      return;
    }
    if (_updatingCourseCover) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Vänta tills kursbilden har uppdaterats innan du förhandsgranskar.',
        );
      }
      return;
    }
    if (_lessonPreviewMode) {
      return;
    }

    final requestId = ++_lessonPreviewRequestId;
    if (!mounted) {
      _lessonPreviewMode = true;
      _lessonPreviewLoading = true;
      _lessonPreviewSurface = null;
      _lessonPreviewError = null;
      return;
    }
    setState(() {
      _lessonPreviewMode = true;
      _lessonPreviewLoading = true;
      _lessonPreviewSurface = null;
      _lessonPreviewError = null;
    });
    await _loadLessonViewPreview(lessonId: lessonId, requestId: requestId);
  }

  bool _matchesCurrentLessonRequest({
    required String lessonId,
    required int requestId,
  }) {
    if (!mounted) return false;
    return _selectedLessonId == lessonId &&
        _lessonContentRequestId == requestId;
  }

  bool _isStaleLessonPreviewRequest({
    required String lessonId,
    required int requestId,
  }) {
    if (!mounted) return true;
    return !_lessonPreviewMode ||
        _selectedLessonId != lessonId ||
        _lessonPreviewRequestId != requestId;
  }

  List<LessonDocumentPreviewMedia> _editorDocumentMedia() {
    if (_isExerciseEditorTarget) {
      return [
        for (final media in _exerciseMedia)
          LessonDocumentPreviewMedia(
            exerciseMediaId: media.exerciseMediaId,
            mediaAssetId: media.mediaAssetId ?? media.media?.mediaId,
            mediaType: media.mediaType,
            state: media.state,
            label: _safeLessonPreviewMediaLabel(media.originalName),
            resolvedUrl: media.media?.resolvedUrl,
            pipelineStage: media.pipelineStage,
          ),
      ];
    }
    return [
      for (final media in _lessonMedia)
        LessonDocumentPreviewMedia(
          lessonMediaId: media.lessonMediaId,
          mediaAssetId: media.mediaAssetId ?? media.media?.mediaId,
          mediaType: media.mediaType,
          state: media.state,
          label: _safeLessonPreviewMediaLabel(media.originalName),
          resolvedUrl: media.media?.resolvedUrl,
          pipelineStage: media.pipelineStage,
          displayOrientation: media.displayOrientation,
        ),
    ];
  }

  String? _safeLessonPreviewMediaLabel(String? label) {
    final normalized = label?.trim();
    if (normalized == null || normalized.isEmpty) {
      return null;
    }
    return normalized;
  }

  List<LessonDocumentPreviewMedia> _lessonViewPreviewMedia(
    LessonViewSurface surface,
  ) {
    return [
      for (final item in surface.media)
        LessonDocumentPreviewMedia(
          lessonMediaId: item.lessonMediaId,
          mediaAssetId: item.media.mediaId,
          mediaType: item.mediaType,
          state: item.media.state,
          resolvedUrl: item.media.resolvedUrl,
          displayOrientation: item.displayOrientation,
        ),
    ];
  }

  Future<void> _loadLessonViewPreview({
    required String lessonId,
    required int requestId,
  }) async {
    try {
      final surface = await _studioRepo.readLessonViewSurfacePreview(lessonId);
      if (surface.lesson.id != lessonId) {
        throw StateError('Lektionsinnehållet hör till fel lektion.');
      }
      if (_isStaleLessonPreviewRequest(
        lessonId: lessonId,
        requestId: requestId,
      )) {
        return;
      }
      if (kDebugMode) {
        final documentJson = surface.lesson.contentDocument
            ?.toCanonicalJsonString();
        if (documentJson != null) {
          _traceLessonString(
            'preview.source.lesson_view_document',
            documentJson,
          );
        }
        debugPrint(
          '[LessonTrace] preview.source.authority=lesson_view_surface '
          'lesson=$lessonId media_count=${surface.media.length} '
          'progression=${surface.progression.reason}',
        );
      }

      setState(() {
        _lessonPreviewLoading = false;
        _lessonPreviewSurface = surface;
        _lessonPreviewError = null;
      });
    } catch (error, stackTrace) {
      if (_isStaleLessonPreviewRequest(
        lessonId: lessonId,
        requestId: requestId,
      )) {
        return;
      }
      final failure = AppFailure.from(error, stackTrace);
      setState(() {
        _lessonPreviewLoading = false;
        _lessonPreviewSurface = null;
        _lessonPreviewError =
            'Kunde inte läsa sparad förhandsgranskning: ${failure.message}';
      });
    }
  }

  void _startInitialLessonPreviewHydration({
    required String lessonId,
    required int requestId,
    required Set<String> initialHydrationIds,
  }) {
    final cache = ref.read(lessonMediaPreviewCacheProvider);
    final batch = cache.beginHydrationBatch(initialHydrationIds);
    if (!_matchesCurrentLessonRequest(
      lessonId: lessonId,
      requestId: requestId,
    )) {
      return;
    }
    _previewHydrationController.start(
      lessonId: lessonId,
      requestId: requestId,
      initialHydrationIds: initialHydrationIds,
      hydratingEmbedIds: batch.hydratingIds,
      settled: batch.settled,
    );
  }

  int _beginCoverAction({required String courseId}) {
    _coverPollTimer?.cancel();
    _coverPollTimer = null;
    _coverPollAttempts = 0;
    _coverPollStartedAt = null;
    _coverActionRequestId += 1;
    _coverActionCourseId = courseId;
    return _coverActionRequestId;
  }

  Future<String?> _resolveStudioCourseImageUrl(CourseStudio course) {
    return Future<String?>.value(course.cover?.resolvedUrl);
  }

  void _logCourseMetaPatchPayload({
    required String courseId,
    required Map<String, Object?> patch,
  }) {
    if (!kDebugMode) return;
    debugPrint(
      '[COURSE_COVER_META_PATCH] course_id=$courseId '
      'cover_media_id=${patch['cover_media_id'] ?? '<absent>'} '
      'cover=<patch-body-only>',
    );
  }

  void _logCourseMetaPatchResponse({
    required String courseId,
    required CourseStudio response,
  }) {
    if (!kDebugMode) return;
    debugPrint(
      '[COURSE_COVER_META_PATCH_RESPONSE] course_id=$courseId '
      'cover_media_id=${response.coverMediaId ?? '<absent>'}',
    );
  }

  void _logCourseMetaReloadResponse({
    required String courseId,
    required CourseStudio response,
  }) {
    if (!kDebugMode) return;
    debugPrint(
      '[COURSE_COVER_META_RELOAD] course_id=$courseId '
      'cover_media_id=${response.coverMediaId ?? '<absent>'}',
    );
  }

  void _logCourseCoverRender({required String source, String? resolvedUrl}) {
    if (!kDebugMode) return;
    final signature = '$source|${resolvedUrl ?? '<none>'}';
    if (_lastCourseCoverRenderSignature == signature) {
      return;
    }
    _lastCourseCoverRenderSignature = signature;
    debugPrint('[COURSE_COVER_RENDER] using=$source');
  }

  void _handleMediaPreviewTap(StudioLessonMediaItem media) {
    if (_suppressNextMediaPreview) {
      _suppressNextMediaPreview = false;
      return;
    }
    if (_isWavMedia(media)) {
      return;
    }
    _previewMedia(media);
  }

  @override
  void initState() {
    super.initState();
    _ensureLessonEditorWebTestIdSupport();
    _previewHydrationController = LessonMediaPreviewHydrationController(
      timeout: _lessonPreviewHydrationTimeout,
    );
    _studioRepo = widget.studioRepository ?? ref.read(studioRepositoryProvider);
    _lessonTitleCtrl.addListener(_handleLessonTitleChanged);
    _logCourseEditorLifecycle('course_editor.initState', <String, Object?>{
      'widgetCourseId': widget.courseId,
      ..._courseEditorLifecycleFields(),
    });
    _uploadSubscription = ref.listenManual<List<UploadJob>>(
      studioUploadQueueProvider,
      _onUploadQueueChanged,
    );
  }

  @override
  void didUpdateWidget(CourseEditorScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    _logCourseEditorLifecycle(
      'course_editor.didUpdateWidget',
      <String, Object?>{
        'oldWidgetCourseId': oldWidget.courseId,
        'newWidgetCourseId': widget.courseId,
        'courseIdChanged': oldWidget.courseId != widget.courseId,
        'studioRepositoryChanged':
            oldWidget.studioRepository != widget.studioRepository,
        'coursesRepositoryChanged':
            oldWidget.coursesRepository != widget.coursesRepository,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_bootstrapStarted) {
      _bootstrapStarted = true;
      _bootstrap();
    }
  }

  @override
  void dispose() {
    _logCourseEditorLifecycle(
      'course_editor.dispose',
      _courseEditorLifecycleFields(),
    );
    _lessonEditorFrameTimingObserver.stop(reason: 'course_editor_dispose');
    _lessonEditorRuntimeTimelineCollector.stop(reason: 'course_editor_dispose');
    _uploadSubscription?.close();
    _courseTitleCtrl.dispose();
    _courseSlugCtrl.dispose();
    _courseDescriptionCtrl.dispose();
    _coursePriceCtrl.dispose();
    _courseDripIntervalCtrl.dispose();
    for (final controller in _courseCustomScheduleCtrls.values) {
      _disposeCourseCustomScheduleController(controller);
    }
    _courseCustomScheduleCtrls.clear();
    _panelScrollController.dispose();
    _lessonTitleCtrl.dispose();
    _lessonTitleFocusNode.dispose();
    _coverPollTimer?.cancel();
    _publishSuccessSnackGuardTimer?.cancel();
    _lessonMediaPollTimer?.cancel();
    _lessonReorderDebounceTimer?.cancel();
    _lessonEditorTestIdRetryTimer?.cancel();
    _lessonEditorSemanticsHandle?.dispose();
    _lessonEditorController.dispose();
    _previewHydrationController.dispose();
    super.dispose();
  }

  Future<void> _bootstrap() async {
    final authState = ref.read(authControllerProvider);
    if (!authState.canEnterApp) {
      if (!mounted) return;
      setState(() {
        _allowed = false;
        _checking = false;
      });
      return;
    }
    try {
      final status = await ref.read(studioRepositoryProvider).fetchStatus();
      final allowed = status.isTeacher;
      List<CourseStudio> myCourses = <CourseStudio>[];
      List<CourseFamilyStudio> myCourseFamilies = <CourseFamilyStudio>[];
      if (allowed) {
        final results = await Future.wait<Object>([
          _studioRepo.myCourses(),
          _studioRepo.myCourseFamilies(),
        ]);
        myCourses = List<CourseStudio>.from(results[0] as List<CourseStudio>);
        myCourseFamilies = List<CourseFamilyStudio>.from(
          results[1] as List<CourseFamilyStudio>,
        );
      }
      if (!mounted) return;
      final initialId = widget.courseId?.trim();
      final selected =
          (initialId != null &&
              initialId.isNotEmpty &&
              _courseById(initialId, myCourses) != null)
          ? initialId
          : _firstCourseId(myCourses);
      setState(() {
        _allowed = allowed;
        _courses = myCourses;
        _courseFamilies = myCourseFamilies;
        _selectedCourseId = selected;
        _managedCourseFamilyId = _courseFamilyManagementTarget(
          selectedCourseId: selected,
          currentValue: null,
          courses: myCourses,
          courseFamilies: myCourseFamilies,
        );
        _checking = false;
      });
      if (_selectedCourseId != null) {
        await _loadCourseMeta();
        await _loadLessons(preserveSelection: false);
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _allowed = false;
        _checking = false;
      });
    }
  }

  Future<void> _loadCourseMeta() async {
    final courseId = _selectedCourseId;
    if (courseId == null) return;
    final requestId = ++_courseMetaRequestId;
    setState(() => _courseMetaLoading = true);
    try {
      final results = await Future.wait<Object>([
        _studioRepo.fetchCourseMeta(courseId),
        _studioRepo.fetchCoursePublicContent(courseId),
      ]);
      final course = results[0] as CourseStudio;
      final publicContent = results[1] as StudioCoursePublicContent;
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _courseMetaRequestId,
        courseId: courseId,
      )) {
        return;
      }
      String? resolvedCoverUrl;
      String? coverError;
      try {
        resolvedCoverUrl = await _resolveStudioCourseImageUrl(course);
      } catch (error, stackTrace) {
        coverError = AppFailure.from(error, stackTrace).message;
      }
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _courseMetaRequestId,
        courseId: courseId,
      )) {
        return;
      }
      _logCourseMetaReloadResponse(courseId: courseId, response: course);
      _courseTitleCtrl.text = course.title;
      _courseSlugCtrl.text = course.slug;
      _courseDescriptionCtrl.text = publicContent.description;
      final priceOre = course.priceAmountCents;
      _coursePriceCtrl.text = priceOre == null
          ? ''
          : formatSekInputFromOre(priceOre);
      _courseDripIntervalCtrl.text =
          course.dripAuthoring.dripIntervalDays?.toString() ?? '';
      _hydrateCourseCustomScheduleControllers(<String, int>{
        for (final row in course.dripAuthoring.customScheduleRows)
          row.lessonId: row.unlockOffsetDays,
      });
      if (mounted) {
        setState(() {
          _courses = _adoptCourseById(_courses, course);
          _courseDripMode = course.dripAuthoring.mode;
          _courseCustomTimelineEntrySourceMode = null;
          _courseScheduleLocked = course.dripAuthoring.scheduleLocked;
          _courseCoverPath = resolvedCoverUrl;
          if (!_updatingCourseCover) {
            _coverPipelineError = coverError;
          }
        });
      }
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _courseMetaRequestId,
        courseId: courseId,
      )) {
        return;
      }
      _showFriendlyErrorSnack('Kunde inte läsa kursmetadata', e, stackTrace);
    } finally {
      if (mounted &&
          !_isStaleRequest(
            requestId: requestId,
            currentId: _courseMetaRequestId,
            courseId: courseId,
          )) {
        setState(() => _courseMetaLoading = false);
      }
    }
  }

  Future<bool> _refreshCourseScheduleAfterStructure(String courseId) async {
    if (!mounted || courseId != _selectedCourseId) return false;
    final requestId = ++_courseStructureMetaRequestId;
    final fullMetaRequestId = _courseMetaRequestId;
    bool isCurrent() =>
        mounted &&
        courseId == _selectedCourseId &&
        requestId == _courseStructureMetaRequestId &&
        fullMetaRequestId == _courseMetaRequestId;
    try {
      final course = await _studioRepo.fetchCourseMeta(courseId);
      if (!isCurrent()) return false;
      setState(() {
        _courses = _adoptCourseById(_courses, course);
        _courseScheduleLocked = course.dripAuthoring.scheduleLocked;
        if (_courseScheduleLocked) {
          _courseDripMode = course.dripAuthoring.mode;
          _courseCustomTimelineEntrySourceMode = null;
          _courseDripIntervalCtrl.text =
              course.dripAuthoring.dripIntervalDays?.toString() ?? '';
          _hydrateCourseCustomScheduleControllers(<String, int>{
            for (final row in course.dripAuthoring.customScheduleRows)
              row.lessonId: row.unlockOffsetDays,
          });
        }
      });
      return true;
    } catch (error, stackTrace) {
      if (isCurrent()) {
        _showFriendlyErrorSnack(
          'Ändringen sparades, men kursschemat kunde inte läsas om',
          error,
          stackTrace,
        );
      }
      return false;
    }
  }

  Future<void> _loadLessons({
    bool preserveSelection = true,
    bool mergeResults = false,
  }) async {
    final courseId = _selectedCourseId;
    if (courseId == null) {
      if (mounted) {
        setState(() {
          _lessons = <LessonStudio>[];
          _lessonExercisesByLessonId.clear();
          _syncTreeBuildResultFromRawHierarchy();
          _setSelectedLessonId(null);
          _setSelectedExerciseId(null);
          _lessonMedia = <StudioLessonMediaItem>[];
          _lessonMediaLessonId = null;
          _exerciseMedia = <StudioExerciseMediaItem>[];
          _exerciseMediaExerciseId = null;
          _lessonsLoadError = null;
          _mediaLoadError = null;
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.booting,
            reason: 'load_lessons_no_course',
          );
        });
      }
      _lessonTitleCtrl
        ..removeListener(_handleLessonTitleChanged)
        ..text = ''
        ..addListener(_handleLessonTitleChanged);
      return;
    }
    final requestId = ++_lessonsRequestId;
    final reconciliationRequest = _captureStructureRequestToken(
      requestGeneration: requestId,
      courseId: courseId,
    );
    if (mounted) {
      setState(() {
        _lessonsLoading = true;
        _lessonsLoadError = null;
      });
    }
    try {
      final list = await _studioRepo.listCourseLessons(courseId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonsRequestId,
        courseId: courseId,
      )) {
        return;
      }
      final lessons = _sortByPosition(
        mergeResults ? _mergeById(_lessons, list) : list,
      );
      final loadedExercisesByLesson = await _loadExercisesForLessons(lessons);
      final exercisesByLesson = mergeResults
          ? _mergeExerciseResults(lessons, loadedExercisesByLesson)
          : loadedExercisesByLesson;
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonsRequestId,
        courseId: courseId,
      )) {
        return;
      }

      final reconciliationDecision = _structureDecisionForResponse(
        request: reconciliationRequest,
        lessons: lessons,
        exercisesByLesson: exercisesByLesson,
      );
      if (reconciliationDecision ==
          CourseEditorStructureReconciliationDecision.ignoredStale) {
        _logStructureReconciliationDecision(
          request: reconciliationRequest,
          decision: reconciliationDecision,
          bootRequested: false,
        );
        return;
      }

      final preservesActiveSession =
          reconciliationDecision !=
          CourseEditorStructureReconciliationDecision.apply;
      if (preservesActiveSession) {
        final reconciledLessons = _preserveActiveLessonStructure(lessons);
        final reconciledExercises = _preserveActiveExerciseStructure(
          exercisesByLesson,
        );
        final incomingActiveTitle = _structureTitleForTarget(
          _selectedReconciliationTarget,
          reconciledLessons,
          reconciledExercises,
        );
        setState(() {
          _lessons = reconciledLessons;
          _lessonExercisesByLessonId
            ..clear()
            ..addAll(reconciledExercises);
          _syncTreeBuildResultFromRawHierarchy();
          _lessonsLoadError = null;
          _mediaLoadError = null;
        });
        if (incomingActiveTitle != null) {
          _reconcileActiveTitleFromStructure(
            request: reconciliationRequest,
            incomingTitle: incomingActiveTitle,
          );
        }
        _ensureCourseCustomScheduleControllers();
        _logStructureReconciliationDecision(
          request: reconciliationRequest,
          decision: reconciliationDecision,
          bootRequested: false,
        );
        return;
      }

      final selected =
          preserveSelection &&
              _selectedLessonId != null &&
              _lessonById(_selectedLessonId, lessons) != null
          ? _selectedLessonId
          : _firstLessonId(lessons);
      final selectedExercise =
          preserveSelection &&
              _selectedExerciseId != null &&
              exercisesByLesson[selected]?.any(
                    (exercise) => exercise.id == _selectedExerciseId,
                  ) ==
                  true
          ? _selectedExerciseId
          : null;
      final selectedChanged = selected != _lessonMediaLessonId;
      setState(() {
        _lessons = lessons;
        _lessonExercisesByLessonId
          ..clear()
          ..addAll(exercisesByLesson);
        _syncTreeBuildResultFromRawHierarchy();
        _setSelectedLessonId(selected);
        _setSelectedExerciseId(selectedExercise);
        _lessonsLoadError = null;
        _mediaLoadError = null;
        _resetLessonEditorBootValues(
          phase: selected == null
              ? _LessonEditorBootPhase.booting
              : _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'load_lessons_selection_applied',
        );
        if (selectedChanged) {
          _lessonMedia = <StudioLessonMediaItem>[];
          _lessonMediaLessonId = selected;
        }
      });
      _ensureCourseCustomScheduleControllers();
      _logStructureReconciliationDecision(
        request: reconciliationRequest,
        decision: reconciliationDecision,
        bootRequested: _selectedLessonId != null,
      );
      if (_selectedLessonId != null) {
        await _bootSelectedLesson();
      } else if (mounted) {
        setState(() {
          _lessonMedia = <StudioLessonMediaItem>[];
          _lessonMediaLessonId = null;
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.booting,
            reason: 'load_lessons_no_selected_lesson',
          );
        });
        _lessonTitleCtrl
          ..removeListener(_handleLessonTitleChanged)
          ..text = ''
          ..addListener(_handleLessonTitleChanged);
      }
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonsRequestId,
        courseId: courseId,
      )) {
        return;
      }
      final failure = AppFailure.from(e, stackTrace);
      if (mounted) {
        setState(
          () => _lessonsLoadError =
              'Kunde inte läsa lektioner: ${failure.message}',
        );
      }
    } finally {
      if (mounted &&
          !_isStaleRequest(
            requestId: requestId,
            currentId: _lessonsRequestId,
            courseId: courseId,
          )) {
        setState(() => _lessonsLoading = false);
      }
    }
  }

  Future<void> _loadLessonMedia({String? lessonId}) async {
    final selectedLessonId = lessonId ?? _selectedLessonId;
    final stopwatch = Stopwatch()..start();
    final sessionResetKeyBefore = _lessonEditorSessionResetKey;
    _logCourseEditorLifecycle(
      'course_editor.load_lesson_media.enter',
      <String, Object?>{
        'requestedLessonId': lessonId,
        'resolvedLessonId': selectedLessonId,
        'endpoint_category': 'lesson_media_list',
        ..._courseEditorLifecycleFields(),
      },
    );
    if (selectedLessonId == null) {
      _stopLessonMediaPolling();
      if (mounted) {
        setState(() {
          _lessonMedia = <StudioLessonMediaItem>[];
          _lessonMediaLessonId = null;
          _mediaLoadError = null;
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.booting,
            reason: 'load_lesson_media_no_selected_lesson',
          );
        });
      }
      _lessonTitleCtrl
        ..removeListener(_handleLessonTitleChanged)
        ..text = ''
        ..addListener(_handleLessonTitleChanged);
      return;
    }
    final courseId = _selectedCourseId;
    final requestId = ++_lessonMediaRequestId;
    _lessonMediaReadyTraceObserved.clear();
    if (_lessonMediaLessonId != selectedLessonId) {
      _stopLessonMediaPolling();
    }
    if (mounted) {
      setState(() {
        _mediaLoading = true;
        _mediaLoadError = null;
        if (_lessonMediaLessonId != selectedLessonId) {
          _lessonMedia = <StudioLessonMediaItem>[];
          _lessonMediaLessonId = selectedLessonId;
        }
      });
    }
    try {
      final media = await _readCanonicalLessonMedia(selectedLessonId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonMediaRequestId,
        courseId: courseId,
        lessonId: selectedLessonId,
      )) {
        return;
      }
      _traceReadyResolvedMediaObservation(
        boundary: 'frontend_media_placements_initial_ready_resolved_observed',
        mediaItems: media,
      );
      final previousMedia = List<StudioLessonMediaItem>.from(_lessonMedia);
      _syncLessonMediaPreviewCache(
        previousMedia: previousMedia,
        nextMedia: media,
      );
      setState(() {
        _lessonMedia = media;
        _lessonMediaLessonId = selectedLessonId;
        _mediaLoadError = null;
        if (_lessonsNeedingRefresh.remove(selectedLessonId)) {
          _mediaStatus = 'Media uppdaterad för lektionen.';
        }
      });
      _invalidateCurrentLessonEditorMediaHydration(
        lessonId: selectedLessonId,
        previousMedia: previousMedia,
        nextMedia: media,
      );
      _logCourseEditorLifecycle(
        'course_editor.load_lesson_media.succeeded',
        <String, Object?>{
          'lessonId': selectedLessonId,
          'requestId': requestId,
          'elapsed_ms': stopwatch.elapsedMilliseconds,
          'endpoint_category': 'lesson_media_list',
          'previousMediaCount': previousMedia.length,
          'nextMediaCount': media.length,
          'session_reset_as_consequence':
              sessionResetKeyBefore != _lessonEditorSessionResetKey,
          ..._courseEditorLifecycleFields(),
        },
      );
      unawaited(
        _refreshLessonMediaAuthoritativeState(
          lessonId: selectedLessonId,
          requestId: requestId,
          mediaItems: media,
        ),
      );
    } catch (e, stackTrace) {
      _logCourseEditorLifecycle(
        'course_editor.load_lesson_media.failed',
        <String, Object?>{
          'lessonId': selectedLessonId,
          'requestId': requestId,
          'elapsed_ms': stopwatch.elapsedMilliseconds,
          'endpoint_category': 'lesson_media_list',
          'errorType': e.runtimeType,
          'session_reset_as_consequence':
              sessionResetKeyBefore != _lessonEditorSessionResetKey,
          ..._courseEditorLifecycleFields(),
        },
      );
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonMediaRequestId,
        courseId: courseId,
        lessonId: selectedLessonId,
      )) {
        return;
      }
      final failure = AppFailure.from(e, stackTrace);
      if (mounted) {
        setState(
          () => _mediaLoadError = 'Kunde inte läsa media: ${failure.message}',
        );
      }
    } finally {
      if (mounted &&
          !_isStaleRequest(
            requestId: requestId,
            currentId: _lessonMediaRequestId,
            courseId: courseId,
            lessonId: selectedLessonId,
          )) {
        setState(() => _mediaLoading = false);
        _updateLessonMediaPolling();
      }
    }
  }

  Future<void> _loadExerciseMedia({String? exerciseId}) async {
    final selectedExerciseId = exerciseId ?? _selectedExerciseId;
    if (selectedExerciseId == null) {
      if (mounted) {
        setState(() {
          _exerciseMedia = <StudioExerciseMediaItem>[];
          _exerciseMediaExerciseId = null;
          _mediaLoadError = null;
        });
      }
      return;
    }
    final courseId = _selectedCourseId;
    final requestId = ++_lessonMediaRequestId;
    if (mounted) {
      setState(() {
        _mediaLoading = true;
        _mediaLoadError = null;
        if (_exerciseMediaExerciseId != selectedExerciseId) {
          _exerciseMedia = <StudioExerciseMediaItem>[];
          _exerciseMediaExerciseId = selectedExerciseId;
        }
      });
    }
    try {
      final media = await _studioRepo.listExerciseMedia(selectedExerciseId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonMediaRequestId,
        courseId: courseId,
        exerciseId: selectedExerciseId,
      )) {
        return;
      }
      setState(() {
        _exerciseMedia = media;
        _exerciseMediaExerciseId = selectedExerciseId;
        _mediaLoadError = null;
      });
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonMediaRequestId,
        courseId: courseId,
        exerciseId: selectedExerciseId,
      )) {
        return;
      }
      final failure = AppFailure.from(e, stackTrace);
      if (mounted) {
        setState(
          () => _mediaLoadError =
              'Kunde inte läsa övningsmedia: ${failure.message}',
        );
      }
    } finally {
      if (mounted &&
          !_isStaleRequest(
            requestId: requestId,
            currentId: _lessonMediaRequestId,
            courseId: courseId,
            exerciseId: selectedExerciseId,
          )) {
        setState(() => _mediaLoading = false);
      }
    }
  }

  bool _lessonMediaHasProcessingPipelineItems() {
    for (final media in _lessonMedia) {
      if (hasPendingLessonMediaRefreshForEditor(media)) return true;
    }
    return false;
  }

  void _updateLessonMediaPolling() {
    final selectedLessonId = _selectedLessonId;
    final shouldPoll =
        selectedLessonId != null &&
        _lessonMediaLessonId == selectedLessonId &&
        _lessonMediaHasProcessingPipelineItems();

    if (!shouldPoll) {
      _stopLessonMediaPolling();
      return;
    }

    _lessonMediaPollTimer ??= Timer.periodic(_lessonMediaPollInterval, (_) {
      _logCourseEditorLifecycle(
        'course_editor.lesson_media_poll_timer_tick',
        <String, Object?>{
          'lessonId': selectedLessonId,
          'poll_in_flight': _lessonMediaPollInFlight,
          'media_loading': _mediaLoading,
          'endpoint_category': 'lesson_media_list',
          ..._courseEditorLifecycleFields(),
        },
      );
      unawaited(_refreshLessonMediaSilently());
    });
  }

  void _stopLessonMediaPolling() {
    _lessonMediaPollTimer?.cancel();
    _lessonMediaPollTimer = null;
  }

  Future<void> _refreshLessonMediaSilently() async {
    if (_lessonMediaPollInFlight || _mediaLoading) return;
    final lessonId = _selectedLessonId;
    if (lessonId == null) return;

    _lessonMediaPollInFlight = true;
    final courseId = _selectedCourseId;
    final requestId = ++_lessonMediaRequestId;
    final stopwatch = Stopwatch()..start();
    final sessionResetKeyBefore = _lessonEditorSessionResetKey;
    _logCourseEditorLifecycle(
      'course_editor.lesson_media_poll_tick_observed',
      <String, Object?>{
        'lessonId': lessonId,
        'requestId': requestId,
        'endpoint_category': 'lesson_media_list',
        ..._courseEditorLifecycleFields(),
      },
    );
    logLessonMediaLatencyTrace(
      boundary: 'frontend_editor_media_poll_start',
      lessonId: lessonId,
      fields: {'request_id': requestId},
    );
    try {
      final media = await _readCanonicalLessonMedia(lessonId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _lessonMediaRequestId,
        courseId: courseId,
        lessonId: lessonId,
      )) {
        return;
      }
      StudioLessonMediaItem? firstReady;
      for (final item in media) {
        if (item.hasReadyResolvedMedia) {
          firstReady = item;
          break;
        }
      }
      logLessonMediaLatencyTrace(
        boundary: 'frontend_editor_media_poll_end',
        lessonId: lessonId,
        mediaAssetId: firstReady?.mediaAssetId,
        lessonMediaId: firstReady?.lessonMediaId,
        mediaType: firstReady?.mediaType,
        assetState: firstReady?.assetState,
        pipelineStage: firstReady?.pipelineStage,
        readyResolved: firstReady != null,
        elapsedMs: stopwatch.elapsedMilliseconds,
        fields: {'request_id': requestId, 'item_count': media.length},
      );
      _traceReadyResolvedMediaObservation(
        boundary: 'frontend_media_placements_poll_ready_resolved_observed',
        mediaItems: media,
      );
      final previousMedia = List<StudioLessonMediaItem>.from(_lessonMedia);
      if (!mounted) return;
      setState(() {
        _lessonMedia = media;
        _lessonMediaLessonId = lessonId;
        _mediaLoadError = null;
      });
      _syncLessonMediaPreviewCache(
        previousMedia: previousMedia,
        nextMedia: media,
      );
      _invalidateCurrentLessonEditorMediaHydration(
        lessonId: lessonId,
        previousMedia: previousMedia,
        nextMedia: media,
      );
      unawaited(
        _refreshLessonMediaAuthoritativeState(
          lessonId: lessonId,
          requestId: requestId,
          mediaItems: media,
        ),
      );
      _logCourseEditorLifecycle(
        'course_editor.lesson_media_refresh.completed',
        <String, Object?>{
          'lessonId': lessonId,
          'requestId': requestId,
          'elapsed_ms': stopwatch.elapsedMilliseconds,
          'endpoint_category': 'lesson_media_list',
          'mediaCount': media.length,
          'session_reset_as_consequence':
              sessionResetKeyBefore != _lessonEditorSessionResetKey,
          ..._courseEditorLifecycleFields(),
        },
      );
    } catch (_) {
      _logCourseEditorLifecycle(
        'course_editor.lesson_media_refresh.failed',
        <String, Object?>{
          'lessonId': lessonId,
          'requestId': requestId,
          'elapsed_ms': stopwatch.elapsedMilliseconds,
          'endpoint_category': 'lesson_media_list',
          'session_reset_as_consequence':
              sessionResetKeyBefore != _lessonEditorSessionResetKey,
          ..._courseEditorLifecycleFields(),
        },
      );
    } finally {
      _lessonMediaPollInFlight = false;
      if (mounted) {
        _updateLessonMediaPolling();
      }
    }
  }

  Future<void> _selectLesson(String lessonId) async {
    if (lessonId == _selectedLessonId) return;
    final canSwitch = await _maybeSaveLessonEdits();
    if (!canSwitch || !mounted) return;
    final needsRefresh = _lessonsNeedingRefresh.remove(lessonId);
    setState(() {
      _setSelectedLessonId(lessonId);
      _setSelectedExerciseId(null);
      _lessonMedia = <StudioLessonMediaItem>[];
      _lessonMediaLessonId = lessonId;
      _exerciseMedia = <StudioExerciseMediaItem>[];
      _exerciseMediaExerciseId = null;
      _mediaLoadError = null;
      _resetLessonEditorBootValues(
        phase: _LessonEditorBootPhase.applyingLessonDocument,
        reason: 'select_lesson',
      );
    });
    await _bootSelectedLesson();
    if (needsRefresh && mounted) {
      setState(() => _mediaStatus = 'Media uppdaterad för lektionen.');
    }
  }

  Future<void> _selectExercise(String lessonId, String exerciseId) async {
    if (exerciseId == _selectedExerciseId && lessonId == _selectedLessonId) {
      return;
    }
    final canSwitch = await _maybeSaveLessonEdits();
    if (!canSwitch || !mounted) return;
    setState(() {
      _selectedLessonId = lessonId;
      _setSelectedExerciseId(exerciseId);
      _lessonPreviewMode = false;
      _exerciseMedia = <StudioExerciseMediaItem>[];
      _exerciseMediaExerciseId = exerciseId;
      _mediaLoadError = null;
      _resetLessonEditorBootValues(
        phase: _LessonEditorBootPhase.applyingLessonDocument,
        reason: 'select_exercise',
      );
    });
    await _bootSelectedLesson();
  }

  Widget _buildLessonListTile(
    BuildContext context,
    CourseEditorLessonRow lesson, {
    required int index,
    required List<CourseEditorExerciseRow> exercises,
  }) {
    final theme = Theme.of(context);
    final lessonId = lesson.lessonId;
    final title = lesson.title;
    final displayPosition = lesson.displayNumber;
    final isSelected =
        lessonId == _selectedLessonId && !_isExerciseEditorTarget;
    final hasSelectedExerciseDescendant =
        lessonId == _selectedLessonId && _isExerciseEditorTarget;
    final hasHiddenSelectedExercise =
        hasSelectedExerciseDescendant && !lesson.isExpanded;
    final hasExercises = lesson.exerciseCount > 0;
    final expansionTooltip = lesson.isExpanded
        ? 'Fäll ihop lektion'
        : 'Expandera lektion';
    final canMutateLessons = !_lessonPreviewMode && !_lessonActionBusy;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Material(
          color: isSelected
              ? theme.colorScheme.primary.withValues(alpha: 0.08)
              : hasHiddenSelectedExercise
              ? theme.colorScheme.secondary.withValues(alpha: 0.06)
              : Colors.transparent,
          borderRadius: BorderRadius.circular(12),
          child: ListTile(
            dense: true,
            contentPadding: const EdgeInsets.symmetric(horizontal: 12),
            leading: SizedBox(
              width: 70,
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  SizedBox.square(
                    dimension: 36,
                    child: hasExercises
                        ? Semantics(
                            label: expansionTooltip,
                            button: true,
                            child: IconButton(
                              tooltip: expansionTooltip,
                              padding: EdgeInsets.zero,
                              constraints: const BoxConstraints.tightFor(
                                width: 36,
                                height: 36,
                              ),
                              onPressed: () => _toggleLessonExpansion(lesson),
                              icon: Icon(
                                lesson.isExpanded
                                    ? Icons.keyboard_arrow_down_rounded
                                    : Icons.keyboard_arrow_right_rounded,
                              ),
                            ),
                          )
                        : const SizedBox.shrink(),
                  ),
                  const SizedBox(width: 4),
                  CircleAvatar(
                    radius: 14,
                    backgroundColor: theme.colorScheme.surfaceContainerHighest,
                    foregroundColor: theme.colorScheme.onSurface,
                    child: Text(
                      displayPosition <= 0 ? '•' : '$displayPosition',
                      style: theme.textTheme.labelSmall,
                    ),
                  ),
                ],
              ),
            ),
            title: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis),
            subtitle: lesson.exerciseCount == 0
                ? null
                : Text(
                    '${lesson.exerciseCount} övningar',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
            trailing: Wrap(
              spacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                IconButton(
                  tooltip: 'Lägg till övning',
                  onPressed: !canMutateLessons
                      ? null
                      : () => _promptCreateExercise(lessonId),
                  icon: const Icon(Icons.add_task_outlined),
                ),
                IconButton(
                  tooltip: 'Ta bort från kursen',
                  onPressed: !canMutateLessons
                      ? null
                      : () => _removeLessonFromCourse(lessonId),
                  icon: const Icon(Icons.delete_outline),
                ),
                if (canMutateLessons)
                  ReorderableDragStartListener(
                    index: index,
                    child: const Icon(Icons.drag_handle_rounded),
                  ),
              ],
            ),
            onTap: () => _selectLesson(lessonId),
          ),
        ),
        if (exercises.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(left: 34, top: 4, bottom: 4),
            child: ReorderableListView.builder(
              key: ValueKey<String>('exercise-reorder-$lessonId'),
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: exercises.length,
              onReorder: (oldIndex, newIndex) =>
                  _handleExerciseReorder(lessonId, oldIndex, newIndex),
              buildDefaultDragHandles: false,
              itemBuilder: (context, exerciseIndex) {
                final exercise = exercises[exerciseIndex];
                return Padding(
                  key: ValueKey<String>(exercise.stableKey),
                  padding: EdgeInsets.zero,
                  child: _buildExerciseListTile(
                    context,
                    exercise,
                    index: exerciseIndex,
                  ),
                );
              },
            ),
          ),
      ],
    );
  }

  Widget _buildExerciseListTile(
    BuildContext context,
    CourseEditorExerciseRow exercise, {
    required int index,
  }) {
    final theme = Theme.of(context);
    final isSelected = exercise.exerciseId == _selectedExerciseId;
    final canMutate = !_lessonPreviewMode && !_lessonActionBusy;
    return Material(
      color: isSelected
          ? theme.colorScheme.secondary.withValues(alpha: 0.10)
          : Colors.transparent,
      borderRadius: BorderRadius.circular(10),
      child: ListTile(
        dense: true,
        contentPadding: const EdgeInsets.only(left: 10, right: 8),
        leading: CircleAvatar(
          radius: 11,
          backgroundColor: theme.colorScheme.secondaryContainer,
          foregroundColor: theme.colorScheme.onSecondaryContainer,
          child: Text(
            '${exercise.displayNumber}',
            style: theme.textTheme.labelSmall,
          ),
        ),
        title: Text(
          exercise.title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        subtitle: Text(
          'Övning • +${exercise.unlockOffsetDays} dagar',
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        trailing: Wrap(
          spacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            IconButton(
              tooltip: 'Ta bort från kursen',
              onPressed: !canMutate
                  ? null
                  : () => _removeExerciseFromCourse(exercise.exerciseId),
              icon: const Icon(Icons.delete_outline),
            ),
            if (canMutate)
              ReorderableDragStartListener(
                index: index,
                child: Tooltip(
                  message: 'Flytta övning',
                  child: Semantics(
                    label: 'Flytta övning',
                    button: true,
                    child: const Icon(Icons.drag_handle_rounded),
                  ),
                ),
              ),
          ],
        ),
        onTap: () =>
            _selectExercise(exercise.parentLessonId, exercise.exerciseId),
      ),
    );
  }

  List<LessonStudio> _reindexLessons(List<LessonStudio> lessons) {
    return List<LessonStudio>.generate(lessons.length, (index) {
      final lesson = lessons[index];
      return lesson.copyWith(position: index + 1);
    }, growable: false);
  }

  void _scheduleLessonReorderSave() {
    _lessonReorderDebounceTimer?.cancel();
    _lessonReorderDebounceTimer = Timer(const Duration(milliseconds: 450), () {
      unawaited(_persistLessonOrder());
    });
  }

  Future<void> _persistLessonOrder() async {
    if (_lessonPreviewMode) {
      return;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _lessons.isEmpty) return;

    final updates = <Map<String, Object?>>[];
    for (var index = 0; index < _lessons.length; index += 1) {
      final lessonId = _lessons[index].id;
      if (lessonId.isEmpty) {
        return;
      }
      updates.add(<String, Object?>{'id': lessonId, 'position': index + 1});
    }

    try {
      await _runWithSpecialOfferDependencyConfirmation<void>(
        ({confirmationHash}) => _studioRepo.reorderCourseLessons(
          courseId,
          updates,
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      await _refreshCourseScheduleAfterStructure(courseId);
    } on _SpecialOfferDependencyCanceled {
      if (!mounted || _selectedCourseId != courseId) return;
      await _loadLessons(preserveSelection: true);
    } catch (error, stackTrace) {
      if (!mounted || _selectedCourseId != courseId) return;
      _showFriendlyErrorSnack('Kunde inte spara ordningen', error, stackTrace);
      await _loadLessons(preserveSelection: true);
    }
  }

  void _handleLessonReorder(int oldIndex, int newIndex) {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_lessonActionBusy || oldIndex == newIndex) return;
    setState(() {
      if (newIndex > oldIndex) newIndex -= 1;
      final reordered = [..._lessons];
      final lesson = reordered.removeAt(oldIndex);
      reordered.insert(newIndex, lesson);
      _lessons = _reindexLessons(reordered);
      _syncTreeBuildResultFromRawHierarchy();
    });
    _scheduleLessonReorderSave();
  }

  Future<void> _handleExerciseReorder(
    String parentLessonId,
    int oldIndex,
    int newIndex,
  ) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_lessonActionBusy) return;

    final courseId = _selectedCourseId;
    if (courseId == null || courseId.isEmpty) return;

    final snapshot = List<StudioLessonExercise>.unmodifiable(
      _exercisesForLesson(parentLessonId),
    );

    CourseEditorExerciseReorderIntent? intent;
    try {
      intent = buildSameParentExerciseReorderIntent(
        parentLessonId: parentLessonId,
        currentExercises: snapshot,
        oldIndex: oldIndex,
        newIndex: newIndex,
      );
    } catch (error, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte flytta övningen', error, stackTrace);
      return;
    }
    if (intent == null) return;
    final reorderIntent = intent;

    setState(() {
      _lessonExercisesByLessonId[parentLessonId] =
          reorderIntent.orderedExercises;
      _syncTreeBuildResultFromRawHierarchy();
    });

    try {
      final reordered = await _studioRepo.reorderLessonExercises(
        parentLessonId,
        reorderIntent.orderedExercises,
      );
      if (!mounted || _selectedCourseId != courseId) return;
      setState(() {
        _lessonExercisesByLessonId[parentLessonId] = reordered.toList(
          growable: false,
        );
        _syncTreeBuildResultFromRawHierarchy();
      });
    } catch (error, stackTrace) {
      if (!mounted || _selectedCourseId != courseId) return;
      _showFriendlyErrorSnack(
        'Kunde inte spara övningsordningen',
        error,
        stackTrace,
      );
      setState(() {
        _lessonExercisesByLessonId[parentLessonId] = snapshot;
        _syncTreeBuildResultFromRawHierarchy();
      });
    }
  }

  LessonStudio? _lessonById(String? id, [List<LessonStudio>? source]) {
    if (id == null || id.isEmpty) return null;
    for (final item in source ?? _lessons) {
      if (item.id == id) return item;
    }
    return null;
  }

  CourseStudio? _courseById(String? id, [List<CourseStudio>? source]) {
    if (id == null || id.isEmpty) return null;
    for (final item in source ?? _courses) {
      if (item.id == id) return item;
    }
    return null;
  }

  CourseFamilyStudio? _courseFamilyById(
    String? id, [
    List<CourseFamilyStudio>? source,
  ]) {
    if (id == null || id.isEmpty) return null;
    for (final item in source ?? _courseFamilies) {
      if (item.id == id) return item;
    }
    return null;
  }

  List<CourseStudio> _adoptCourseById(
    List<CourseStudio> courses,
    CourseStudio course,
  ) {
    var replaced = false;
    final merged = courses
        .map((existing) {
          if (existing.id != course.id) return existing;
          replaced = true;
          return course;
        })
        .toList(growable: true);
    if (!replaced) {
      merged.insert(0, course);
    }
    return merged;
  }

  List<CourseStudio> _sortCoursesWithinFamily(List<CourseStudio> courses) {
    final sorted = [...courses];
    sorted.sort((left, right) {
      final positionCompare = left.groupPosition.compareTo(right.groupPosition);
      if (positionCompare != 0) {
        return positionCompare;
      }
      final titleCompare = left.title.toLowerCase().compareTo(
        right.title.toLowerCase(),
      );
      if (titleCompare != 0) {
        return titleCompare;
      }
      return left.id.compareTo(right.id);
    });
    return sorted;
  }

  List<_CourseFamilySummary> _courseFamilySummaries([
    List<CourseStudio>? source,
  ]) {
    final grouped = <String, List<CourseStudio>>{};
    final order = <String>[];
    for (final course in source ?? _courses) {
      final courseGroupId = course.courseGroupId.trim();
      if (courseGroupId.isEmpty) {
        continue;
      }
      final bucket = grouped.putIfAbsent(courseGroupId, () {
        order.add(courseGroupId);
        return <CourseStudio>[];
      });
      bucket.add(course);
    }
    return [
      for (final courseGroupId in order)
        _CourseFamilySummary(
          courseGroupId: courseGroupId,
          name:
              _courseFamilyById(courseGroupId)?.name ??
              _defaultCourseFamilyName,
          courses: _sortCoursesWithinFamily(grouped[courseGroupId]!),
        ),
    ];
  }

  _CourseFamilySummary? _selectedCourseFamilySummary([
    List<CourseStudio>? source,
  ]) {
    final selectedCourse = _courseById(_selectedCourseId, source);
    if (selectedCourse == null) {
      return null;
    }
    for (final family in _courseFamilySummaries(source)) {
      if (family.courseGroupId == selectedCourse.courseGroupId) {
        return family;
      }
    }
    return null;
  }

  String _coursePositionSummary(CourseStudio course) {
    return _courseStepLabel(course.groupPosition);
  }

  CourseFamilyStudio? _currentCourseFamily([
    List<CourseStudio>? courses,
    List<CourseFamilyStudio>? families,
  ]) {
    final selectedCourse = _courseById(_selectedCourseId, courses);
    if (selectedCourse != null) {
      return _courseFamilyById(selectedCourse.courseGroupId, families);
    }
    final activeFamilyId = _selectedCourseFamilyIdForCourseSelection(
      courses: courses,
      courseFamilies: families,
    );
    return _courseFamilyById(activeFamilyId, families);
  }

  String? _courseFamilyManagementTarget({
    required String? selectedCourseId,
    required String? currentValue,
    List<CourseStudio>? courses,
    List<CourseFamilyStudio>? courseFamilies,
  }) {
    final availableFamilies = courseFamilies ?? _courseFamilies;
    if (currentValue != null &&
        currentValue.isNotEmpty &&
        _courseFamilyById(currentValue, availableFamilies) != null) {
      return currentValue;
    }
    final selectedCourse = _courseById(selectedCourseId, courses);
    if (selectedCourse != null &&
        _courseFamilyById(selectedCourse.courseGroupId, availableFamilies) !=
            null) {
      return selectedCourse.courseGroupId;
    }
    if (availableFamilies.isEmpty) {
      return null;
    }
    return availableFamilies.first.id;
  }

  CourseFamilyStudio? _managedCourseFamily([
    List<CourseFamilyStudio>? families,
  ]) {
    final targetId = _courseFamilyManagementTarget(
      selectedCourseId: _selectedCourseId,
      currentValue: _managedCourseFamilyId,
      courseFamilies: families,
    );
    return _courseFamilyById(targetId, families);
  }

  String? _selectedCourseFamilyIdForCourseSelection({
    List<CourseStudio>? courses,
    List<CourseFamilyStudio>? courseFamilies,
  }) {
    return _courseFamilyManagementTarget(
      selectedCourseId: _selectedCourseId,
      currentValue: _managedCourseFamilyId,
      courses: courses,
      courseFamilies: courseFamilies,
    );
  }

  List<CourseStudio> _coursesForSelectedFamily([
    List<CourseStudio>? source,
    List<CourseFamilyStudio>? courseFamilies,
  ]) {
    final selectedFamilyId = _selectedCourseFamilyIdForCourseSelection(
      courses: source,
      courseFamilies: courseFamilies,
    );
    if (selectedFamilyId == null || selectedFamilyId.isEmpty) {
      return const <CourseStudio>[];
    }
    return _sortCoursesWithinFamily([
      for (final course in source ?? _courses)
        if (course.courseGroupId == selectedFamilyId) course,
    ]);
  }

  String? _firstCourseId(List<CourseStudio> items) {
    for (final item in items) {
      if (item.id.isNotEmpty) {
        return item.id;
      }
    }
    return null;
  }

  String? _firstLessonId(List<LessonStudio> items) {
    for (final item in items) {
      if (item.id.isNotEmpty) {
        return item.id;
      }
    }
    return null;
  }

  List<DropdownMenuItem<String>> _courseDropdownItems() {
    final items = <DropdownMenuItem<String>>[];
    for (final course in _coursesForSelectedFamily()) {
      final id = course.id;
      if (id.isEmpty) continue;
      final title = course.title;
      items.add(DropdownMenuItem<String>(value: id, child: Text(title)));
    }
    return items;
  }

  Future<void> _handleManagedCourseFamilyChanged(String familyId) async {
    final nextFamilyId = familyId.trim();
    if (nextFamilyId.isEmpty) {
      return;
    }
    final currentFamilyId = _selectedCourseFamilyIdForCourseSelection();
    if (nextFamilyId == currentFamilyId) {
      return;
    }
    final canSwitch = await _maybeSaveLessonEdits();
    if (!canSwitch || !mounted) {
      return;
    }

    final selectedCourse = _courseById(_selectedCourseId);
    final clearSelectedCourse =
        selectedCourse != null && selectedCourse.courseGroupId != nextFamilyId;

    if (clearSelectedCourse) {
      setState(() {
        _prepareCourseBoundarySelection(
          courseId: null,
          managedCourseFamilyId: nextFamilyId,
        );
      });
      return;
    }

    setState(() {
      _managedCourseFamilyId = nextFamilyId;
    });
  }

  String? _lessonCourseId(String? lessonId) {
    final lesson = _lessonById(lessonId);
    final courseId = lesson?.courseId;
    if (courseId != null && courseId.isNotEmpty) return courseId;
    return _selectedCourseId;
  }

  int _positionValue(LessonStudio item) {
    return item.position;
  }

  List<LessonStudio> _sortByPosition(List<LessonStudio> items) {
    final sorted = [...items];
    sorted.sort((a, b) => _positionValue(a).compareTo(_positionValue(b)));
    return sorted;
  }

  List<LessonStudio> _mergeById(
    List<LessonStudio> existing,
    List<LessonStudio> incoming,
  ) {
    final existingById = <String, LessonStudio>{};
    for (final item in existing) {
      existingById[item.id] = item;
    }
    final merged = <LessonStudio>[];
    for (final item in incoming) {
      final existingItem = existingById[item.id];
      if (existingItem != null) {
        merged.add(
          existingItem.copyWith(
            courseId: item.courseId,
            lessonTitle: item.lessonTitle,
            position: item.position,
          ),
        );
        existingById.remove(item.id);
      } else {
        merged.add(item);
      }
    }
    for (final item in existingById.values) {
      merged.add(item);
    }
    return merged;
  }

  List<StudioLessonExercise> _mergeExercisesById(
    Iterable<StudioLessonExercise> existing,
    Iterable<StudioLessonExercise> incoming,
  ) {
    final existingById = <String, StudioLessonExercise>{
      for (final exercise in existing) exercise.id: exercise,
    };
    final merged = <StudioLessonExercise>[];
    for (final exercise in incoming) {
      merged.add(exercise);
      existingById.remove(exercise.id);
    }
    merged.addAll(existingById.values);
    return _sortExercisesByPosition(merged);
  }

  Map<String, List<StudioLessonExercise>> _mergeExerciseResults(
    List<LessonStudio> lessons,
    Map<String, List<StudioLessonExercise>> incoming,
  ) {
    return <String, List<StudioLessonExercise>>{
      for (final lesson in lessons)
        lesson.id: _mergeExercisesById(
          _lessonExercisesByLessonId[lesson.id] ??
              const <StudioLessonExercise>[],
          incoming[lesson.id] ?? const <StudioLessonExercise>[],
        ),
    };
  }

  List<LessonStudio> _preserveActiveLessonStructure(
    List<LessonStudio> lessons,
  ) {
    final selectedLessonId = _selectedLessonId;
    if (selectedLessonId == null ||
        _lessonById(selectedLessonId, lessons) != null) {
      return lessons;
    }
    final activeLesson = _lessonById(selectedLessonId);
    if (activeLesson == null) return lessons;
    return _sortByPosition(<LessonStudio>[...lessons, activeLesson]);
  }

  Map<String, List<StudioLessonExercise>> _preserveActiveExerciseStructure(
    Map<String, List<StudioLessonExercise>> exercisesByLesson,
  ) {
    final selectedLessonId = _selectedLessonId;
    final selectedExerciseId = _selectedExerciseId;
    if (selectedLessonId == null || selectedExerciseId == null) {
      return exercisesByLesson;
    }
    final existing =
        exercisesByLesson[selectedLessonId] ?? const <StudioLessonExercise>[];
    if (existing.any((exercise) => exercise.id == selectedExerciseId)) {
      return exercisesByLesson;
    }
    final activeExercise = _exerciseById(selectedExerciseId);
    if (activeExercise == null) return exercisesByLesson;
    return <String, List<StudioLessonExercise>>{
      ...exercisesByLesson,
      selectedLessonId: _sortExercisesByPosition(<StudioLessonExercise>[
        ...existing,
        activeExercise,
      ]),
    };
  }

  String? _structureTitleForTarget(
    CourseEditorReconciliationTarget? target,
    List<LessonStudio> lessons,
    Map<String, List<StudioLessonExercise>> exercisesByLesson,
  ) {
    if (target == null) return null;
    switch (target.kind) {
      case CourseEditorReconciliationTargetKind.lesson:
        return _lessonById(target.id, lessons)?.lessonTitle;
      case CourseEditorReconciliationTargetKind.exercise:
        for (final exercise
            in exercisesByLesson[target.parentLessonId] ??
                const <StudioLessonExercise>[]) {
          if (exercise.id == target.id) return exercise.exerciseTitle;
        }
        return null;
    }
  }

  void _reconcileActiveTitleFromStructure({
    required CourseEditorStructureRequestToken request,
    required String incomingTitle,
  }) {
    final locallyDirty = _lessonTitleDirty;
    final decision = decideCourseEditorTitleReconciliation(
      incomingTitle: incomingTitle,
      currentTitle: _lessonTitleCtrl.text,
      requestTitleEditRevision: request.titleEditRevision,
      currentTitleEditRevision: _lessonTitleEditRevision,
      locallyDirty: locallyDirty,
      interactionActive: _lessonTitleInteractionActive,
    );
    if (decision == CourseEditorTitleReconciliationDecision.apply) {
      _setLessonTitleFieldValue(incomingTitle);
      _lastSavedLessonTitle = incomingTitle;
    } else if (decision == CourseEditorTitleReconciliationDecision.noOp &&
        !locallyDirty &&
        request.titleEditRevision == _lessonTitleEditRevision) {
      _lastSavedLessonTitle = incomingTitle;
    }
    _logCourseEditorLifecycle(
      'course_editor.title_reconciliation_decided',
      <String, Object?>{
        'request_id': request.requestGeneration,
        'target_type': request.target?.kind.name,
        'target_id': request.target?.id,
        'request_title_revision': request.titleEditRevision,
        'current_title_revision': _lessonTitleEditRevision,
        'title_dirty': locallyDirty,
        'title_interaction_active': _lessonTitleInteractionActive,
        'reconciliation_decision': decision.name,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  void _handleLessonTitleChanged() {
    _lessonTitleEditRevision += 1;
    _logCourseEditorLifecycle(
      'course_editor.lesson_title_change_observed',
      <String, Object?>{
        'title_length': _lessonTitleCtrl.text.length,
        'trimmed_title_length': _lessonTitleCtrl.text.trim().length,
        'documentReadyGateOpen': _isSelectedLessonDocumentReady(),
        'previewMode': _lessonPreviewMode,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (_lessonPreviewMode) return;
    if (!_isSelectedLessonDocumentReady()) return;
    if (!mounted) return;
    setState(() {});
    _logCourseEditorLifecycle(
      'course_editor.lesson_title_dirty_changed',
      <String, Object?>{
        'titleDirty': _lessonTitleDirty,
        'nextDirty': _lessonContentDirty,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  Future<List<StudioLessonMediaItem>> _readCanonicalLessonMedia(
    String lessonId,
  ) => _studioRepo.listLessonMedia(lessonId);

  Map<String, String> _lessonMediaTypesByIdForSelectedLesson() {
    final lessonId = _selectedLessonId;
    if (lessonId == null) return const <String, String>{};
    if (_lessonMediaLessonId != lessonId) return const <String, String>{};
    if (_lessonMedia.isEmpty) return const <String, String>{};

    return <String, String>{
      for (final media in _lessonMedia) media.lessonMediaId: media.mediaType,
    };
  }

  Map<String, String> _exerciseMediaTypesByIdForSelectedExercise() {
    final exerciseId = _selectedExerciseId;
    if (exerciseId == null) return const <String, String>{};
    if (_exerciseMediaExerciseId != exerciseId) return const <String, String>{};
    if (_exerciseMedia.isEmpty) return const <String, String>{};

    return <String, String>{
      for (final media in _exerciseMedia)
        media.exerciseMediaId: media.mediaType,
    };
  }

  bool _requiresAuthoritativeEditorReadiness(StudioLessonMediaItem media) {
    final mediaType = media.mediaType;
    return mediaType == 'image' || mediaType == 'video' || mediaType == 'audio';
  }

  LessonMediaPreviewStatus? _previewStatusForMedia(
    StudioLessonMediaItem media,
  ) {
    final lessonMediaId = media.lessonMediaId;
    if (lessonMediaId.isEmpty) return null;
    return ref.read(lessonMediaPreviewCacheProvider).peekStatus(lessonMediaId);
  }

  bool _hasCanonicalDeliveryMedia(StudioLessonMediaItem media) {
    return media.hasReadyResolvedMedia;
  }

  bool _canInsertLessonMedia(StudioLessonMediaItem media) {
    return hasInsertReadyLessonMediaForEditor(media);
  }

  bool _canPreviewLessonMedia({
    required StudioLessonMediaItem media,
    required bool isWavMedia,
  }) {
    if (media.lessonMediaId.isEmpty) {
      return false;
    }
    if (isWavMedia) {
      return false;
    }
    final previewStatus = _previewStatusForMedia(media);
    if (_requiresAuthoritativeEditorReadiness(media)) {
      final previewState = previewStatus?.state;
      if (_isImageMedia(media) || _isVideoMedia(media)) {
        if (previewState != LessonMediaPreviewState.ready &&
            previewState != LessonMediaPreviewState.failed) {
          return false;
        }
      } else if (previewState != LessonMediaPreviewState.ready) {
        return false;
      }
    }
    return _hasCanonicalDeliveryMedia(media);
  }

  Set<String> _lessonMediaIdsFromRows(
    Iterable<StudioLessonMediaItem> mediaItems,
  ) {
    return mediaItems
        .map((media) => media.lessonMediaId)
        .where((id) => id.isNotEmpty)
        .toSet();
  }

  void _traceReadyResolvedMediaObservation({
    required String boundary,
    required Iterable<StudioLessonMediaItem> mediaItems,
  }) {
    for (final media in mediaItems) {
      if (!media.hasReadyResolvedMedia || media.lessonMediaId.isEmpty) {
        continue;
      }
      if (!_lessonMediaReadyTraceObserved.add(media.lessonMediaId)) {
        continue;
      }
      logLessonMediaLatencyTrace(
        boundary: boundary,
        lessonId: media.lessonId,
        mediaAssetId: media.mediaAssetId,
        lessonMediaId: media.lessonMediaId,
        mediaType: media.mediaType,
        assetState: media.assetState,
        pipelineStage: media.pipelineStage,
        readyResolved: true,
      );
    }
  }

  void _syncLessonMediaPreviewCache({
    required List<StudioLessonMediaItem> previousMedia,
    required List<StudioLessonMediaItem> nextMedia,
  }) {
    final cache = ref.read(lessonMediaPreviewCacheProvider);
    if (_didLessonMediaPreviewStateChange(previousMedia, nextMedia)) {
      cache.invalidate(
        _lessonMediaIdsFromRows(<StudioLessonMediaItem>[
          ...previousMedia,
          ...nextMedia,
        ]),
      );
    }
    cache.primeFromLessonMedia(nextMedia);
  }

  Future<void> _refreshLessonMediaAuthoritativeState({
    required String lessonId,
    required int requestId,
    required Iterable<StudioLessonMediaItem> mediaItems,
  }) async {
    final ids = mediaItems
        .where(_requiresAuthoritativeEditorReadiness)
        .map((media) => media.lessonMediaId)
        .where((id) => id.isNotEmpty)
        .toSet()
        .toList(growable: false);
    if (ids.isEmpty) return;

    await ref.read(lessonMediaPreviewCacheProvider).prefetch(ids);
    if (_isStaleRequest(
      requestId: requestId,
      currentId: _lessonMediaRequestId,
      courseId: _selectedCourseId,
      lessonId: lessonId,
    )) {
      return;
    }
    if (mounted) {
      setState(() {});
    }
  }

  bool _didLessonMediaPreviewStateChange(
    List<StudioLessonMediaItem> previousMedia,
    List<StudioLessonMediaItem> nextMedia,
  ) {
    return didLessonMediaPreviewIdentityChange(previousMedia, nextMedia);
  }

  void _invalidateCurrentLessonEditorMediaHydration({
    required String lessonId,
    required List<StudioLessonMediaItem> previousMedia,
    required List<StudioLessonMediaItem> nextMedia,
  }) {
    final selectedMatches = _selectedLessonId == lessonId;
    final stateChanged = _didLessonMediaPreviewStateChange(
      previousMedia,
      nextMedia,
    );
    _logCourseEditorLifecycle(
      'course_editor.media_hydration_check',
      <String, Object?>{
        'lessonId': lessonId,
        'selectedMatches': selectedMatches,
        'mediaStateChanged': stateChanged,
        'previousMediaCount': previousMedia.length,
        'nextMediaCount': nextMedia.length,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (!selectedMatches) return;
    if (!stateChanged) return;
    _resetLessonPreviewHydrationValues(bumpRevision: true);
    _logCourseEditorLifecycle(
      'course_editor.media_hydration_revision_bumped',
      <String, Object?>{
        'lessonId': lessonId,
        ..._courseEditorLifecycleFields(),
      },
    );
  }

  Set<String> _embeddedLessonMediaIdsFromDocument(LessonDocument document) {
    final ids = <String>{};
    for (final block in document.blocks) {
      if (block is LessonMediaBlock && block.lessonMediaId.isNotEmpty) {
        ids.add(block.lessonMediaId);
      }
    }
    return ids;
  }

  Set<String> _currentLessonEmbeddedMediaIds() {
    return _embeddedLessonMediaIdsFromDocument(
      _lessonEditorController.currentDocument ?? _lessonDocument,
    );
  }

  bool _lessonAlreadyContainsMediaId(String lessonMediaId) {
    if (lessonMediaId.isEmpty) return false;
    return _currentLessonEmbeddedMediaIds().contains(lessonMediaId);
  }

  Set<String> _embeddedExerciseMediaIdsFromDocument(LessonDocument document) {
    final ids = <String>{};
    for (final block in document.blocks) {
      if (block is LessonMediaBlock && block.exerciseMediaId.isNotEmpty) {
        ids.add(block.exerciseMediaId);
      }
    }
    return ids;
  }

  Set<String> _currentExerciseEmbeddedMediaIds() {
    return _embeddedExerciseMediaIdsFromDocument(
      _lessonEditorController.currentDocument ?? _lessonDocument,
    );
  }

  bool _exerciseAlreadyContainsMediaId(String exerciseMediaId) {
    if (exerciseMediaId.isEmpty) return false;
    return _currentExerciseEmbeddedMediaIds().contains(exerciseMediaId);
  }

  String? _canonicalLessonMediaUrl(StudioLessonMediaItem media) {
    final resolvedUrl = media.media?.resolvedUrl?.trim();
    if (resolvedUrl == null || resolvedUrl.isEmpty) {
      return null;
    }
    return resolvedUrl;
  }

  Future<String?> _resolveLessonMediaDeliveryUrlForMedia(
    StudioLessonMediaItem media,
  ) async {
    return _canonicalLessonMediaUrl(media);
  }

  Future<String?> _resolveLessonMediaPreviewUrlForMedia(
    StudioLessonMediaItem media,
  ) async {
    final preview = await ref
        .read(lessonMediaPreviewCacheProvider)
        .getSettledOrFetch(media.lessonMediaId);
    return preview?.visualUrl;
  }

  void _traceLessonString(String label, String value) {
    if (!kDebugMode) return;
    final hash = stableTraceHash(value);
    debugPrint('[LessonTrace] $label length=${value.length} sha256=$hash');
  }

  void _setLessonTitleFieldValue(String title) {
    if (_lessonTitleCtrl.text == title) return;
    _lessonTitleCtrl.removeListener(_handleLessonTitleChanged);
    _lessonTitleCtrl.value = TextEditingValue(
      text: title,
      selection: TextSelection.collapsed(offset: title.length),
    );
    _lessonTitleCtrl.addListener(_handleLessonTitleChanged);
  }

  Future<void> _finishLessonDocumentBoot({
    required String lessonId,
    String? exerciseId,
    required int requestId,
    required LessonDocument storedDocument,
    required String storedTitle,
    required String contentEtag,
    bool explicitReload = false,
  }) async {
    final dirtyBeforeFinish = _lessonContentDirty;
    final controllerDirtyBeforeFinish = _lessonEditorController.dirty;
    _logCourseEditorLifecycle(
      'course_editor.finish_lesson_document_boot.enter',
      <String, Object?>{
        'lessonId': lessonId,
        'exerciseId': exerciseId,
        'requestId': requestId,
        'storedBlockCount': storedDocument.blocks.length,
        'storedTextLength': _lessonDocumentApproxPlainTextLength(
          storedDocument,
        ),
        'explicitReload': explicitReload,
        'dirtyBeforeFinish': dirtyBeforeFinish,
        'controllerDirtyBeforeFinish': controllerDirtyBeforeFinish,
        ..._courseEditorLifecycleFields(comparisonDocument: storedDocument),
      },
    );
    final normalizedEtag = contentEtag.trim();
    if (normalizedEtag.isEmpty) {
      _logCourseEditorLifecycle(
        'course_editor.finish_lesson_document_boot.invalid_etag',
        <String, Object?>{
          'lessonId': lessonId,
          'exerciseId': exerciseId,
          'requestId': requestId,
          ..._courseEditorLifecycleFields(comparisonDocument: storedDocument),
        },
      );
      if (mounted) {
        setState(() {
          _lessonContentLoadError =
              'Lektionsinnehållet saknar giltig versionsmarkör.';
          _lessonEditorBootPhase = _LessonEditorBootPhase.error;
        });
      }
      return;
    }
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: lessonId,
          exerciseId: exerciseId,
        )) {
      _logCourseEditorLifecycle(
        'course_editor.finish_lesson_document_boot.stale_or_unmounted',
        <String, Object?>{
          'lessonId': lessonId,
          'exerciseId': exerciseId,
          'requestId': requestId,
          ..._courseEditorLifecycleFields(comparisonDocument: storedDocument),
        },
      );
      return;
    }
    final targetId = exerciseId ?? lessonId;
    final initialHydrationIds = _isExerciseEditorTarget
        ? <String>{}
        : _embeddedLessonMediaIdsFromDocument(storedDocument);

    if (kDebugMode) {
      _traceLessonString(
        'load.stored_document',
        storedDocument.toCanonicalJsonString(),
      );
    }

    _setLessonTitleFieldValue(storedTitle);
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: lessonId,
          exerciseId: exerciseId,
        )) {
      _logCourseEditorLifecycle(
        'course_editor.finish_lesson_document_boot.stale_after_title',
        <String, Object?>{
          'lessonId': lessonId,
          'exerciseId': exerciseId,
          'requestId': requestId,
          ..._courseEditorLifecycleFields(comparisonDocument: storedDocument),
        },
      );
      return;
    }
    setState(() {
      _documentReadyLessonId = targetId;
      _documentReadyRequestId = requestId;
      _lessonContentHydratedLessonId = targetId;
      if (explicitReload) {
        _bumpLessonEditorSessionResetKey();
      }
      _lessonDocument = storedDocument;
      _lessonDocumentInsertionIndex = null;
      _lastSavedLessonDocument = storedDocument;
      _lastSavedLessonTitle = storedTitle;
      _lastSavedLessonContentEtag = normalizedEtag;
      _lessonContentLoadError = null;
      _lessonEditorBootPhase = _LessonEditorBootPhase.fullyStable;
    });
    _logCourseEditorLifecycle(
      'course_editor.finish_lesson_document_boot.applied',
      <String, Object?>{
        'lessonId': lessonId,
        'exerciseId': exerciseId,
        'targetId': targetId,
        'requestId': requestId,
        'explicitReload': explicitReload,
        'dirtyBeforeFinish': dirtyBeforeFinish,
        'controllerDirtyBeforeFinish': controllerDirtyBeforeFinish,
        'dirtyClearedByFinish':
            dirtyBeforeFinish || controllerDirtyBeforeFinish,
        ..._courseEditorLifecycleFields(comparisonDocument: storedDocument),
      },
    );
    if (!_isExerciseEditorTarget && initialHydrationIds.isNotEmpty) {
      _startInitialLessonPreviewHydration(
        lessonId: lessonId,
        requestId: requestId,
        initialHydrationIds: initialHydrationIds,
      );
    }
  }

  Future<void> _bootSelectedExercise({bool explicitReload = false}) async {
    final exerciseId = _selectedExerciseId;
    if (exerciseId == null) return;
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_exercise.enter',
      <String, Object?>{
        'exerciseId': exerciseId,
        'explicitReload': explicitReload,
        ..._courseEditorLifecycleFields(),
      },
    );
    final exercise = _exerciseById(exerciseId);
    if (exercise == null) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_exercise.missing_exercise',
        <String, Object?>{
          'exerciseId': exerciseId,
          ..._courseEditorLifecycleFields(),
        },
      );
      if (mounted) {
        setState(() {
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.error,
            errorMessage: 'Övningen kunde inte hittas i strukturdata.',
          );
        });
      }
      return;
    }
    _setLessonTitleFieldValue(exercise.exerciseTitle);

    final requestId = ++_lessonContentRequestId;
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_exercise.request_started',
      <String, Object?>{
        'exerciseId': exerciseId,
        'lessonId': exercise.lessonId,
        'requestId': requestId,
        'explicitReload': explicitReload,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (mounted) {
      setState(() {
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'boot_selected_exercise_request_started',
        );
      });
    }
    await _awaitBootShellFrame();
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: exercise.lessonId,
          exerciseId: exerciseId,
        )) {
      return;
    }
    late final StudioExerciseContentRead content;
    try {
      content = await _studioRepo.readExerciseContent(exerciseId);
    } catch (error, stackTrace) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_exercise.read_failed',
        <String, Object?>{
          'exerciseId': exerciseId,
          'requestId': requestId,
          'errorType': error.runtimeType,
          ..._courseEditorLifecycleFields(),
        },
      );
      if (!mounted ||
          _isStaleRequest(
            requestId: requestId,
            currentId: _lessonContentRequestId,
            courseId: _selectedCourseId,
            lessonId: exercise.lessonId,
            exerciseId: exerciseId,
          )) {
        return;
      }
      final failure = AppFailure.from(error, stackTrace);
      setState(() {
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.error,
          errorMessage: 'Kunde inte läsa övningsinnehåll: ${failure.message}',
        );
      });
      return;
    }
    if (content.exerciseId != exerciseId) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_exercise.content_mismatch',
        <String, Object?>{
          'exerciseId': exerciseId,
          'contentExerciseId': content.exerciseId,
          'requestId': requestId,
          ..._courseEditorLifecycleFields(
            comparisonDocument: content.contentDocument,
          ),
        },
      );
      if (mounted) {
        setState(() {
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.error,
            errorMessage: 'Övningsinnehållet hör till fel övning.',
          );
        });
      }
      return;
    }
    if (mounted) {
      setState(() {
        _exerciseMedia = content.media;
        _exerciseMediaExerciseId = exerciseId;
      });
    }
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_exercise.read_succeeded',
      <String, Object?>{
        'exerciseId': exerciseId,
        'requestId': requestId,
        'mediaCount': content.media.length,
        ..._courseEditorLifecycleFields(
          comparisonDocument: content.contentDocument,
        ),
      },
    );
    await _finishLessonDocumentBoot(
      lessonId: exercise.lessonId,
      exerciseId: exerciseId,
      requestId: requestId,
      storedDocument: content.contentDocument,
      storedTitle: exercise.exerciseTitle,
      contentEtag: content.etag,
      explicitReload: explicitReload,
    );
  }

  Future<void> _bootSelectedLesson({bool explicitReload = false}) async {
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_lesson.enter',
      <String, Object?>{
        'explicitReload': explicitReload,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (_selectedExerciseId != null) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_lesson.delegating_to_exercise',
        <String, Object?>{
          'explicitReload': explicitReload,
          ..._courseEditorLifecycleFields(),
        },
      );
      await _bootSelectedExercise(explicitReload: explicitReload);
      return;
    }
    final lessonId = _selectedLessonId;
    if (lessonId == null) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_lesson.no_lesson',
        _courseEditorLifecycleFields(),
      );
      if (mounted) {
        setState(() {
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.booting,
            reason: 'boot_selected_lesson_no_lesson',
          );
        });
      }
      return;
    }
    final lesson = _lessonById(lessonId);
    if (lesson == null) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_lesson.missing_lesson',
        <String, Object?>{
          'lessonId': lessonId,
          ..._courseEditorLifecycleFields(),
        },
      );
      if (mounted) {
        setState(() {
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.error,
            errorMessage: 'Lektionen kunde inte hittas i strukturdata.',
          );
        });
      }
      return;
    }
    final storedTitle = lesson.lessonTitle;
    _setLessonTitleFieldValue(storedTitle);

    final requestId = ++_lessonContentRequestId;
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_lesson.request_started',
      <String, Object?>{
        'lessonId': lessonId,
        'requestId': requestId,
        'explicitReload': explicitReload,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (mounted) {
      setState(() {
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'boot_selected_lesson_request_started',
        );
      });
    }
    await _awaitBootShellFrame();
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: lessonId,
        )) {
      return;
    }
    await _loadLessonMedia(lessonId: lessonId);
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: lessonId,
        )) {
      return;
    }
    late final StudioLessonContentRead content;
    try {
      content = await _studioRepo.readLessonContent(lessonId);
    } catch (error, stackTrace) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_lesson.read_failed',
        <String, Object?>{
          'lessonId': lessonId,
          'requestId': requestId,
          'errorType': error.runtimeType,
          ..._courseEditorLifecycleFields(),
        },
      );
      if (!mounted ||
          _isStaleRequest(
            requestId: requestId,
            currentId: _lessonContentRequestId,
            courseId: _selectedCourseId,
            lessonId: lessonId,
          )) {
        return;
      }
      final failure = AppFailure.from(error, stackTrace);
      setState(() {
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.error,
          errorMessage: 'Kunde inte läsa lektionsinnehåll: ${failure.message}',
        );
      });
      return;
    }
    if (content.lessonId != lessonId) {
      _logCourseEditorLifecycle(
        'course_editor.boot_selected_lesson.content_mismatch',
        <String, Object?>{
          'lessonId': lessonId,
          'contentLessonId': content.lessonId,
          'requestId': requestId,
          ..._courseEditorLifecycleFields(
            comparisonDocument: content.contentDocument,
          ),
        },
      );
      if (mounted) {
        setState(() {
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.error,
            errorMessage: 'Lektionsinnehållet hör till fel lektion.',
          );
        });
      }
      return;
    }
    _logCourseEditorLifecycle(
      'course_editor.boot_selected_lesson.read_succeeded',
      <String, Object?>{
        'lessonId': lessonId,
        'requestId': requestId,
        'mediaCount': content.media.length,
        ..._courseEditorLifecycleFields(
          comparisonDocument: content.contentDocument,
        ),
      },
    );
    await _finishLessonDocumentBoot(
      lessonId: lessonId,
      requestId: requestId,
      storedDocument: content.contentDocument,
      storedTitle: storedTitle,
      contentEtag: content.etag,
      explicitReload: explicitReload,
    );
  }

  Future<void> _reloadSelectedLessonDocumentExplicitly() async {
    _logCourseEditorLifecycle(
      'course_editor.explicit_reload_requested',
      <String, Object?>{
        'reason': 'reload_selected_lesson_document',
        ..._courseEditorLifecycleFields(),
      },
    );
    await _bootSelectedLesson(explicitReload: true);
  }

  Future<void> _resetLessonEdits() async {
    final requestId = ++_lessonContentRequestId;
    final lessonId = _selectedLessonId;
    final exerciseId = _selectedExerciseId;
    final targetId = exerciseId ?? lessonId;
    if (targetId == null) return;
    final contentEtag = _lastSavedLessonContentEtag;
    if (contentEtag == null || contentEtag.trim().isEmpty) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Lektionsinnehållet måste laddas innan det kan återställas.',
        );
      }
      return;
    }
    _logCourseEditorLifecycle(
      'course_editor.explicit_reload_requested',
      <String, Object?>{
        'reason': 'reset_lesson_edits',
        'requestId': requestId,
        ..._courseEditorLifecycleFields(),
      },
    );
    if (mounted) {
      setState(() {
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'reset_lesson_edits',
        );
      });
    }
    await _awaitBootShellFrame();
    if (exerciseId != null) {
      await _bootSelectedExercise(explicitReload: true);
      return;
    }
    final selectedLessonId = lessonId;
    if (selectedLessonId == null) return;
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: selectedLessonId,
        )) {
      return;
    }
    await _loadLessonMedia(lessonId: selectedLessonId);
    if (!mounted ||
        _isStaleRequest(
          requestId: requestId,
          currentId: _lessonContentRequestId,
          courseId: _selectedCourseId,
          lessonId: selectedLessonId,
        )) {
      return;
    }
    await _finishLessonDocumentBoot(
      lessonId: selectedLessonId,
      requestId: requestId,
      storedDocument: _lastSavedLessonDocument,
      storedTitle: _lastSavedLessonTitle,
      contentEtag: contentEtag,
      explicitReload: true,
    );
  }

  int _currentLessonPosition() {
    final lesson = _lessonById(_selectedLessonId);
    return lesson?.position ?? 0;
  }

  Future<bool> _saveLessonContent({bool showSuccessSnack = true}) async {
    _logCourseEditorLifecycle('course_editor.save.requested', <String, Object?>{
      'trigger': showSuccessSnack ? 'manual' : 'auto',
      'showSuccessSnack': showSuccessSnack,
      ..._courseEditorLifecycleFields(),
    });
    if (!_requireEditModeForMutation()) {
      _logCourseEditorLifecycle('course_editor.save.skipped', <String, Object?>{
        'reason': 'edit_mode_required',
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        ..._courseEditorLifecycleFields(),
      });
      return false;
    }
    final lessonId = _selectedLessonId;
    final exerciseId = _selectedExerciseId;
    final targetId = exerciseId ?? lessonId;
    final isExerciseTarget = exerciseId != null;
    final courseId = _selectedCourseId;

    if (targetId == null || lessonId == null || courseId == null) {
      _logCourseEditorLifecycle('course_editor.save.skipped', <String, Object?>{
        'reason': 'missing_target',
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        ..._courseEditorLifecycleFields(),
      });
      showSnack(context, 'Välj en kurs och lektion att spara.');
      return false;
    }
    if (_lessonContentSaving) {
      _logCourseEditorLifecycle('course_editor.save.skipped', <String, Object?>{
        'reason': 'save_already_in_flight',
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        ..._courseEditorLifecycleFields(),
      });
      return false;
    }
    final contentEtag = _lastSavedLessonContentEtag;
    if (!_isSelectedLessonDocumentReady() ||
        contentEtag == null ||
        contentEtag.trim().isEmpty) {
      _logCourseEditorLifecycle('course_editor.save.skipped', <String, Object?>{
        'reason': 'document_not_ready',
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'content_etag_present': contentEtag?.trim().isNotEmpty ?? false,
        ..._courseEditorLifecycleFields(),
      });
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Lektionsinnehållet måste laddas innan det kan sparas.',
        );
      }
      return false;
    }

    final title = _lessonTitleCtrl.text.trim();
    if (title.isEmpty) {
      _logCourseEditorLifecycle('course_editor.save.skipped', <String, Object?>{
        'reason': 'empty_title',
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'title_length': _lessonTitleCtrl.text.length,
        ..._courseEditorLifecycleFields(),
      });
      showSnack(context, 'Titel krävs.');
      return false;
    }
    late final LessonEditorSaveSnapshot saveSnapshot;
    late final LessonDocument contentDocument;
    try {
      saveSnapshot = _lessonEditorController.snapshotForSave();
      _logCourseEditorLifecycle(
        'course_editor.save.snapshot_taken',
        <String, Object?>{
          'trigger': showSuccessSnack ? 'manual' : 'auto',
          'snapshotLessonId': saveSnapshot.lessonId,
          'snapshotSessionId': saveSnapshot.sessionId,
          'snapshotRevision': saveSnapshot.revision,
          'snapshotNodeCount': saveSnapshot.document.blocks.length,
          ..._courseEditorLifecycleFields(
            comparisonDocument: saveSnapshot.document,
          ),
        },
      );
      if (saveSnapshot.lessonId != targetId) {
        throw StateError('Lektionsinnehållet hör till fel redigeringssession.');
      }
      contentDocument = isExerciseTarget
          ? saveSnapshot.document.validate(
              mediaTypesByExerciseMediaId:
                  _exerciseMediaTypesByIdForSelectedExercise(),
              target: LessonDocumentMediaTarget.exercise,
            )
          : saveSnapshot.document.validate(
              mediaTypesByLessonMediaId:
                  _lessonMediaTypesByIdForSelectedLesson(),
              target: LessonDocumentMediaTarget.lesson,
            );
    } catch (error, stackTrace) {
      _logCourseEditorLifecycle(
        'course_editor.save.snapshot_failed',
        <String, Object?>{
          'trigger': showSuccessSnack ? 'manual' : 'auto',
          'errorType': error.runtimeType,
          ..._courseEditorLifecycleFields(),
        },
      );
      _showFriendlyErrorSnack('Kunde inte spara lektion', error, stackTrace);
      return false;
    }

    final serializationStopwatch = Stopwatch()..start();
    _logCourseEditorLifecycle(
      'course_editor.save.serialization_started',
      <String, Object?>{
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'targetId': targetId,
        ..._courseEditorLifecycleFields(comparisonDocument: contentDocument),
      },
    );
    final contentJson = contentDocument.toCanonicalJsonString();
    final lastSavedJson = _lastSavedLessonDocument.toCanonicalJsonString();
    final contentChanged = !contentDocument.hasSameCanonicalContentAs(
      _lastSavedLessonDocument,
    );
    _logCourseEditorLifecycle(
      'course_editor.save.serialization_completed',
      <String, Object?>{
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'targetId': targetId,
        'elapsed_ms': serializationStopwatch.elapsedMilliseconds,
        'content_hash': stableTraceHash(contentJson),
        'last_saved_content_hash': stableTraceHash(lastSavedJson),
        'content_changed': contentChanged,
        ..._courseEditorLifecycleFields(comparisonDocument: contentDocument),
      },
    );

    if (kDebugMode) {
      debugPrint(
        '[LessonTrace] save.trigger=${showSuccessSnack ? 'manual' : 'auto'} '
        'dirty=$_lessonContentDirty saving=$_lessonContentSaving',
      );
      _traceLessonString('save.payload.content_document', contentJson);
      _traceLessonString('state.last_saved_document', lastSavedJson);
      debugPrint(
        '[LessonTrace] compare.payload_vs_last_saved '
        'equal=${!contentChanged}',
      );
      debugPrint(
        '[LessonEditor] saving target=$targetId course=$courseId '
        'contentDocumentLen=${contentJson.length}',
      );
    }

    setState(() => _lessonContentSaving = true);
    final token = _captureEditorToken();
    try {
      StudioLessonContentWriteResult? updatedContent;
      StudioExerciseContentWriteResult? updatedExerciseContent;
      LessonStudio? updatedStructure;
      StudioLessonExercise? updatedExercise;
      if (isExerciseTarget) {
        if (contentChanged) {
          final contentPatchStopwatch = Stopwatch()..start();
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_started',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'exercise_content_save',
              'exerciseId': exerciseId,
              'requestId': _lessonContentRequestId,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentDocument,
              ),
            },
          );
          final contentResult = await _studioRepo.updateExerciseContent(
            exerciseId,
            contentDocument: contentDocument,
            ifMatch: contentEtag,
          );
          updatedExerciseContent = contentResult;
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_completed',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'exercise_content_save',
              'exerciseId': exerciseId,
              'elapsed_ms': contentPatchStopwatch.elapsedMilliseconds,
              'etag_present': contentResult.etag.trim().isNotEmpty,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentResult.contentDocument,
              ),
            },
          );
        } else {
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_skipped',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'exercise_content_save',
              'reason': 'content_unchanged',
              'exerciseId': exerciseId,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentDocument,
              ),
            },
          );
        }
        final structurePatchStopwatch = Stopwatch()..start();
        _logCourseEditorLifecycle(
          'course_editor.save.structure_patch_started',
          <String, Object?>{
            'trigger': showSuccessSnack ? 'manual' : 'auto',
            'endpoint_category': 'exercise_structure_save',
            'exerciseId': exerciseId,
            'title_length': title.length,
            ..._courseEditorLifecycleFields(),
          },
        );
        updatedExercise = await _studioRepo.updateLessonExerciseStructure(
          exerciseId,
          exerciseTitle: title,
        );
        _logCourseEditorLifecycle(
          'course_editor.save.structure_patch_completed',
          <String, Object?>{
            'trigger': showSuccessSnack ? 'manual' : 'auto',
            'endpoint_category': 'exercise_structure_save',
            'exerciseId': exerciseId,
            'elapsed_ms': structurePatchStopwatch.elapsedMilliseconds,
            ..._courseEditorLifecycleFields(),
          },
        );
      } else {
        if (contentChanged) {
          final contentPatchStopwatch = Stopwatch()..start();
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_started',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'lesson_content_save',
              'lessonId': lessonId,
              'requestId': _lessonContentRequestId,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentDocument,
              ),
            },
          );
          final contentResult = await _studioRepo.updateLessonContent(
            lessonId,
            contentDocument: contentDocument,
            ifMatch: contentEtag,
          );
          updatedContent = contentResult;
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_completed',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'lesson_content_save',
              'lessonId': lessonId,
              'elapsed_ms': contentPatchStopwatch.elapsedMilliseconds,
              'etag_present': contentResult.etag.trim().isNotEmpty,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentResult.contentDocument,
              ),
            },
          );
        } else {
          _logCourseEditorLifecycle(
            'course_editor.save.content_patch_skipped',
            <String, Object?>{
              'trigger': showSuccessSnack ? 'manual' : 'auto',
              'endpoint_category': 'lesson_content_save',
              'reason': 'content_unchanged',
              'lessonId': lessonId,
              ..._courseEditorLifecycleFields(
                comparisonDocument: contentDocument,
              ),
            },
          );
        }
        final structurePatchStopwatch = Stopwatch()..start();
        _logCourseEditorLifecycle(
          'course_editor.save.structure_patch_started',
          <String, Object?>{
            'trigger': showSuccessSnack ? 'manual' : 'auto',
            'endpoint_category': 'lesson_structure_save',
            'lessonId': lessonId,
            'title_length': title.length,
            ..._courseEditorLifecycleFields(),
          },
        );
        updatedStructure = await _runWithSpecialOfferDependencyConfirmation(
          ({confirmationHash}) => _studioRepo.updateLessonStructure(
            lessonId,
            lessonTitle: title,
            position: _currentLessonPosition(),
            specialOfferDependencyConfirmationHash: confirmationHash,
          ),
        );
        _logCourseEditorLifecycle(
          'course_editor.save.structure_patch_completed',
          <String, Object?>{
            'trigger': showSuccessSnack ? 'manual' : 'auto',
            'endpoint_category': 'lesson_structure_save',
            'lessonId': lessonId,
            'elapsed_ms': structurePatchStopwatch.elapsedMilliseconds,
            ..._courseEditorLifecycleFields(),
          },
        );
      }

      if (!mounted || !_isEditorTokenValid(token)) return false;

      final canonicalContentDocument =
          updatedContent?.contentDocument ??
          updatedExerciseContent?.contentDocument ??
          _lastSavedLessonDocument;
      final backendDocumentApplied =
          updatedContent != null || updatedExerciseContent != null;
      _logCourseEditorLifecycle(
        'course_editor.save.acknowledge_started',
        <String, Object?>{
          'trigger': showSuccessSnack ? 'manual' : 'auto',
          'backend_document_applied': backendDocumentApplied,
          'snapshotRevision': saveSnapshot.revision,
          ..._courseEditorLifecycleFields(
            comparisonDocument: canonicalContentDocument,
          ),
        },
      );
      final acknowledgementResult = _lessonEditorController.acknowledgeSave(
        snapshot: saveSnapshot,
        document: canonicalContentDocument,
      );
      _logCourseEditorLifecycle(
        'course_editor.save.acknowledge_completed',
        <String, Object?>{
          'trigger': showSuccessSnack ? 'manual' : 'auto',
          'acknowledged': acknowledgementResult.acknowledged,
          'acknowledgementStatus': acknowledgementResult.status.name,
          'dirtyAfterAcknowledge': acknowledgementResult.dirtyAfterAcknowledge,
          'baselineUpdated': acknowledgementResult.baselineUpdated,
          'activeDraftSynchronized':
              acknowledgementResult.activeDraftSynchronized,
          'rejectionReason': acknowledgementResult.rejectionReason?.name,
          'backend_document_applied': backendDocumentApplied,
          'controllerDirtyAfterAcknowledge': _lessonEditorController.dirty,
          ..._courseEditorLifecycleFields(
            comparisonDocument: canonicalContentDocument,
          ),
        },
      );

      setState(() {
        if (updatedStructure != null) {
          final nextStructure = updatedStructure;
          _lessons = _lessons
              .map((lesson) => lesson.id == lessonId ? nextStructure : lesson)
              .toList();
        }
        if (updatedExercise != null) {
          final nextExercise = updatedExercise;
          final parentLessonId = nextExercise.lessonId;
          _lessonExercisesByLessonId[parentLessonId] = _sortExercisesByPosition(
            _exercisesForLesson(parentLessonId).map(
              (exercise) =>
                  exercise.id == nextExercise.id ? nextExercise : exercise,
            ),
          );
        }
        if (updatedStructure != null || updatedExercise != null) {
          _syncTreeBuildResultFromRawHierarchy();
        }
        if (updatedContent != null || updatedExerciseContent != null) {
          _lessonDocument = canonicalContentDocument;
          _lessonDocumentInsertionIndex = _clampedLessonDocumentInsertionIndex(
            _lessonDocumentInsertionIndex,
            canonicalContentDocument,
          );
          _lastSavedLessonDocument = canonicalContentDocument;
        }
        _lastSavedLessonTitle = title;
        if (updatedContent != null) {
          _lastSavedLessonContentEtag = updatedContent.etag;
        }
        if (updatedExerciseContent != null) {
          _lastSavedLessonContentEtag = updatedExerciseContent.etag;
        }
      });

      if (mounted && context.mounted && showSuccessSnack) {
        showSnack(
          context,
          isExerciseTarget ? 'Övning sparad.' : 'Lektion sparad.',
        );
      }
      return true;
    } on DioException catch (error) {
      _logCourseEditorLifecycle('course_editor.save.failed', <String, Object?>{
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'failure_class': 'dio_exception',
        'status_code': error.response?.statusCode,
        'status_class': error.response?.statusCode == null
            ? 'no_status'
            : '${error.response!.statusCode! ~/ 100}xx',
        ..._courseEditorLifecycleFields(),
      });
      if (error.response?.statusCode == 412 ||
          error.response?.statusCode == 428) {
        if (mounted) {
          setState(() {
            _resetLessonEditorBootValues(
              phase: _LessonEditorBootPhase.error,
              errorMessage:
                  'Lektionsinnehållet har ändrats. Ladda om innehållet innan du sparar igen.',
            );
          });
        }
      }
      final message = _friendlyDioMessage(error);
      if (mounted && context.mounted) {
        showSnack(context, 'Kunde inte spara lektion: $message');
      }
      return false;
    } on _SpecialOfferDependencyCanceled {
      _logCourseEditorLifecycle('course_editor.save.failed', <String, Object?>{
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'failure_class': 'special_offer_dependency_canceled',
        ..._courseEditorLifecycleFields(),
      });
      return false;
    } catch (e, stackTrace) {
      _logCourseEditorLifecycle('course_editor.save.failed', <String, Object?>{
        'trigger': showSuccessSnack ? 'manual' : 'auto',
        'failure_class': e.runtimeType.toString(),
        ..._courseEditorLifecycleFields(),
      });
      _showFriendlyErrorSnack('Kunde inte spara lektion', e, stackTrace);
      return false;
    } finally {
      if (mounted) setState(() => _lessonContentSaving = false);
    }
  }

  Future<bool> _maybeSaveLessonEdits() async {
    if (kDebugMode) {
      debugPrint(
        '[LessonTrace] maybeSaveLessonEdits dirty=$_lessonContentDirty '
        'selectedLessonId=${_selectedLessonId ?? 'none'}',
      );
    }
    if (_lessonPreviewMode) {
      if (_lessonContentDirty && mounted && context.mounted) {
        showSnack(
          context,
          'Växla till Redigera för att spara eller återställa ändringar.',
        );
      }
      return !_lessonContentDirty;
    }
    if (!_lessonContentDirty) return true;
    return _saveLessonContent(showSuccessSnack: false);
  }

  Future<void> _insertMagicLink() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final labelController = TextEditingController(text: 'Boka nu');
    final urlController = TextEditingController(text: '/');

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Magic-link-knapp'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: labelController,
              decoration: const InputDecoration(
                labelText: 'Knapptext',
                hintText: 'Till exempel: Boka session',
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: urlController,
              decoration: const InputDecoration(
                labelText: 'Deeplink',
                hintText: 'https://example.com/boka eller /boka',
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          GradientButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Infoga'),
          ),
        ],
      ),
    );

    if (confirmed != true) {
      labelController.dispose();
      urlController.dispose();
      return;
    }

    final label = labelController.text.trim();
    final url = urlController.text.trim();

    labelController.dispose();
    urlController.dispose();

    if (label.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Titel krävs.');
      }
      return;
    }

    if (url.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Deeplink krävs.');
      }
      return;
    }

    final inserted = _lessonEditorController.insertCta(
      label: label,
      targetUrl: url,
    );
    if (!inserted && mounted && context.mounted) {
      showSnack(context, 'Lektionsinnehållet är inte redo för CTA.');
    }
  }

  Widget _buildLessonContentEditor(
    BuildContext context, {
    bool expandEditor = false,
    double editorHeight = 320,
  }) {
    final isExerciseTarget =
        _selectedEditorTargetKind == _StudioEditorTargetKind.exercise;
    final targetMediaTypes = isExerciseTarget
        ? _exerciseMedia.map((media) => media.mediaType)
        : _lessonMedia.map((media) => media.mediaType);
    final hasVideo = targetMediaTypes.contains('video');
    final hasAudio = targetMediaTypes.contains('audio');

    final badges = <Widget>[];
    if (hasVideo || hasAudio) {
      final label = hasVideo && hasAudio
          ? 'Innehåller video & ljud'
          : hasVideo
          ? 'Innehåller video'
          : 'Innehåller ljud';
      badges.add(
        Chip(
          label: Text(label),
          visualDensity: VisualDensity.compact,
          avatar: Icon(
            hasVideo
                ? Icons.movie_creation_outlined
                : Icons.audiotrack_outlined,
            size: 16,
          ),
        ),
      );
    }
    final canInsertTargetMedia =
        _selectedCourseId != null &&
        _selectedLessonId != null &&
        (!isExerciseTarget || _selectedExerciseId != null);
    final titleLabel = isExerciseTarget ? 'Övningstitel' : 'Lektionstitel';
    final titleHint = isExerciseTarget
        ? 'Till exempel: Reflektionsövning'
        : 'Till exempel: Introduktion';
    final saveLabel = isExerciseTarget
        ? 'Spara övningsinnehåll'
        : 'Spara lektionsinnehåll';

    _scheduleLessonEditorTestIdSync();
    final editorTargetId = _selectedEditorTargetId;
    final hostLessonId = editorTargetId ?? '';
    final hostEnabled = !_lessonPreviewMode && _isSelectedLessonDocumentReady();
    _updateLessonEditorRuntimeObservers(
      context: context,
      editorTargetId: hostLessonId,
      enabled: hostEnabled,
    );
    _logLessonEditorHostLifecycle(
      editorTargetId: hostLessonId,
      enabled: hostEnabled,
    );
    final editorSurface = Container(
      key: const ValueKey<String>('lesson_editor_live_surface'),
      child: _wrapLessonEditorForWebTestIds(
        LessonEditorSessionHost(
          key: const ValueKey<String>(_lessonEditorTestId),
          lessonId: hostLessonId,
          document: _lessonDocument,
          controller: _lessonEditorController,
          rehydrationKey: _lessonEditorSessionResetKey,
          media: _editorDocumentMedia(),
          enabled: hostEnabled,
          minHeight: 280,
          onDirtyChanged: _handleLessonDocumentDirtyChanged,
          onInsertionIndexChanged: _rememberLessonDocumentInsertionIndex,
        ),
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TextField(
          controller: _lessonTitleCtrl,
          focusNode: _lessonTitleFocusNode,
          decoration: InputDecoration(
            labelText: titleLabel,
            hintText: titleHint,
          ),
        ),
        if (badges.isNotEmpty) ...[
          gap8,
          Wrap(spacing: 8, runSpacing: 4, children: badges),
        ],
        _buildPreviewHydrationBanner(context),
        gap12,
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            EditorMediaControls(
              onInsertVideo: canInsertTargetMedia
                  ? () => _handleMediaToolbarUpload(_UploadKind.video)
                  : null,
              onInsertAudio: canInsertTargetMedia
                  ? () => _handleMediaToolbarUpload(_UploadKind.audio)
                  : null,
            ),
            FilledButton.icon(
              key: const Key('editor_media_controls_insert_image'),
              onPressed: canInsertTargetMedia
                  ? () => _handleMediaToolbarUpload(_UploadKind.image)
                  : null,
              style: FilledButton.styleFrom(
                backgroundColor: Theme.of(context).colorScheme.primary,
                foregroundColor: Theme.of(context).colorScheme.onPrimary,
              ),
              icon: const Icon(Icons.image_outlined),
              label: const Text('Infoga bild'),
            ),
            FilledButton.icon(
              key: const Key('editor_media_controls_upload_pdf'),
              onPressed: canInsertTargetMedia
                  ? () => _handleMediaToolbarUpload(_UploadKind.pdf)
                  : null,
              style: FilledButton.styleFrom(
                backgroundColor: Theme.of(context).colorScheme.primary,
                foregroundColor: Theme.of(context).colorScheme.onPrimary,
              ),
              icon: const Icon(Icons.picture_as_pdf_outlined),
              label: const Text('Infoga PDF'),
            ),
            OutlinedButton.icon(
              key: const Key('editor_insert_cta'),
              onPressed: canInsertTargetMedia ? _insertMagicLink : null,
              icon: const Icon(Icons.auto_fix_high_rounded),
              label: const Text('Infoga CTA'),
            ),
          ],
        ),
        gap12,
        if (expandEditor)
          Expanded(child: editorSurface)
        else
          SizedBox(height: editorHeight, child: editorSurface),
        gap12,
        Row(
          children: [
            GradientButton.icon(
              onPressed: !_lessonContentDirty || _lessonContentSaving
                  ? null
                  : _saveLessonContent,
              icon: _lessonContentSaving
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.save_outlined),
              label: Text(saveLabel),
            ),
            const SizedBox(width: 12),
            OutlinedButton.icon(
              onPressed: !_lessonContentDirty || _lessonContentSaving
                  ? null
                  : _resetLessonEdits,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Återställ'),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildPreviewHydrationBanner(BuildContext context) {
    final selectedLessonId = _selectedLessonId;
    final requestId = _lessonContentRequestId;
    if (selectedLessonId == null) {
      return const SizedBox.shrink();
    }

    return ValueListenableBuilder<LessonMediaPreviewHydrationSnapshot>(
      valueListenable: _previewHydrationController,
      builder: (context, snapshot, _) {
        if (!snapshot.matchesRequest(
              lessonId: selectedLessonId,
              requestId: requestId,
            ) ||
            snapshot.hydratingEmbedIds.isEmpty) {
          return const SizedBox.shrink();
        }

        final hydrationSignature = _previewHydrationSignature(snapshot);
        if (_dismissedPreviewHydrationSignature == hydrationSignature) {
          return const SizedBox.shrink();
        }

        final pendingCount = snapshot.hydratingEmbedIds.length;
        final totalCount = snapshot.initialHydrationIds.length;

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            gap12,
            LessonPreviewHydrationBanner(
              pendingCount: pendingCount,
              totalCount: totalCount,
              onDismiss: () {
                setState(() {
                  _dismissedPreviewHydrationSignature = hydrationSignature;
                });
              },
            ),
          ],
        );
      },
    );
  }

  String _previewHydrationSignature(
    LessonMediaPreviewHydrationSnapshot snapshot,
  ) {
    return [
      snapshot.lessonId,
      snapshot.requestId,
      snapshot.runId,
      snapshot.revision,
    ].join('|');
  }

  Widget _buildLessonEditorBootShell(BuildContext context) {
    final theme = Theme.of(context);
    final isApplying =
        _lessonEditorBootPhase == _LessonEditorBootPhase.applyingLessonDocument;
    final isError = _lessonEditorBootPhase == _LessonEditorBootPhase.error;
    final title = isError
        ? 'Lektionsinnehållet kunde inte laddas'
        : isApplying
        ? 'Laddar lektionsinnehåll…'
        : 'Förbereder editorn…';
    final detail = isError
        ? (_lessonContentLoadError ??
              'Ladda om innehållet innan du fortsätter.')
        : isApplying
        ? 'Editorn blir redigerbar så snart rätt lektion har laddats.'
        : 'Välj en lektion för att börja redigera.';

    Widget actionPlaceholder({required IconData icon, required String label}) {
      return FilledButton.icon(
        onPressed: null,
        icon: Icon(icon),
        label: Text(label),
      );
    }

    return Semantics(
      identifier: 'editor-boot-shell',
      child: Column(
        key: const ValueKey<String>('lesson_editor_boot_shell'),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            height: 56,
            decoration: BoxDecoration(
              color: theme.colorScheme.surfaceContainerHighest,
              borderRadius: BorderRadius.circular(12),
            ),
          ),
          gap12,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              actionPlaceholder(
                icon: Icons.image_outlined,
                label: 'Infoga bild',
              ),
              actionPlaceholder(
                icon: Icons.movie_creation_outlined,
                label: 'Infoga video',
              ),
              actionPlaceholder(
                icon: Icons.audiotrack_outlined,
                label: 'Infoga ljud',
              ),
            ],
          ),
          gap12,
          Expanded(
            child: Container(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: Colors.black.withValues(alpha: 0.10)),
                color: Colors.white.withValues(alpha: 0.92),
              ),
              child: Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (isError)
                        Icon(
                          Icons.error_outline_rounded,
                          size: 32,
                          color: theme.colorScheme.error,
                        )
                      else
                        const SizedBox(
                          width: 28,
                          height: 28,
                          child: CircularProgressIndicator(strokeWidth: 3),
                        ),
                      const SizedBox(height: 16),
                      Text(
                        title,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        detail,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      if (isError) ...[
                        const SizedBox(height: 16),
                        FilledButton.icon(
                          onPressed: _selectedLessonId == null
                              ? null
                              : _reloadSelectedLessonDocumentExplicitly,
                          icon: const Icon(Icons.refresh_rounded),
                          label: const Text('Ladda om innehåll'),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ),
          ),
          gap12,
          Row(
            children: [
              GradientButton.icon(
                onPressed: null,
                icon: const Icon(Icons.save_outlined),
                label: const Text('Spara lektionsinnehåll'),
              ),
              const SizedBox(width: 12),
              OutlinedButton.icon(
                onPressed: null,
                icon: const Icon(Icons.refresh_rounded),
                label: const Text('Återställ'),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildLessonPreviewMode(BuildContext context) {
    final theme = Theme.of(context);
    final previewSurface = _lessonPreviewSurface;
    final surfaceLessonTitle = previewSurface?.lesson.lessonTitle.trim() ?? '';
    final persistedLessonTitle = _lastSavedLessonTitle.trim();
    final fallbackLessonTitle =
        _lessonById(_selectedLessonId)?.lessonTitle.trim() ?? '';
    final previewTitle = surfaceLessonTitle.isNotEmpty
        ? surfaceLessonTitle
        : persistedLessonTitle.isNotEmpty
        ? persistedLessonTitle
        : fallbackLessonTitle.isNotEmpty
        ? fallbackLessonTitle
        : 'Lektion';
    final previewDocument = previewSurface?.lesson.contentDocument;
    final previewMedia = previewSurface == null
        ? const <LessonDocumentPreviewMedia>[]
        : _lessonViewPreviewMedia(previewSurface);
    final previewPricing = previewSurface?.pricing;
    final previewCta = previewSurface?.cta;
    final previewError = _lessonPreviewError;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          previewTitle,
          style: theme.textTheme.headlineSmall?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        gap6,
        Text(
          'Skrivskyddad förhandsgranskning av sparat innehåll.',
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
        gap12,
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            const Chip(
              key: ValueKey<String>('lesson_preview_live_badge'),
              label: Text('Live preview'),
            ),
            if (previewSurface != null)
              Chip(
                key: const ValueKey<String>('lesson_preview_progression_badge'),
                label: Text(previewSurface.progression.reason),
              ),
            if (previewPricing != null)
              Chip(
                key: const ValueKey<String>('lesson_preview_pricing_badge'),
                label: Text(previewPricing.formatted),
              ),
            if (previewCta != null)
              Chip(
                key: const ValueKey<String>('lesson_preview_cta_badge'),
                label: Text(previewCta.textId),
              ),
          ],
        ),
        gap12,
        LessonDocumentReadingModeToggle(
          value: _lessonPreviewReadingMode,
          onChanged: (mode) {
            setState(() => _lessonPreviewReadingMode = mode);
          },
        ),
        gap12,
        Expanded(
          child: _lessonPreviewLoading
              ? const Center(child: CircularProgressIndicator())
              : previewDocument == null
              ? Center(
                  child: Text(
                    previewError ??
                        previewCta?.reasonText ??
                        previewCta?.textId ??
                        'Sparad förhandsgranskning kunde inte läsas.',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: previewError == null
                          ? theme.colorScheme.onSurfaceVariant
                          : theme.colorScheme.error,
                    ),
                    textAlign: TextAlign.center,
                  ),
                )
              : SingleChildScrollView(
                  padding: EdgeInsets.zero,
                  child: LessonDocumentPreview(
                    document: previewDocument,
                    media: previewMedia,
                    readingMode: _lessonPreviewReadingMode,
                  ),
                ),
        ),
      ],
    );
  }

  Widget _buildLessonEditorWorkspace(BuildContext context) {
    final theme = Theme.of(context);
    final titleStyle = theme.textTheme.titleLarge?.copyWith(
      fontWeight: FontWeight.w700,
    );
    final hasSelectedEditorTarget = _selectedEditorTargetId != null;
    final isDocumentReady = _isSelectedLessonDocumentReady();
    final canSwitchModes =
        hasSelectedEditorTarget && isDocumentReady && !_isExerciseEditorTarget;

    return GlassCard(
      padding: p16,
      borderRadius: BorderRadius.circular(20),
      opacity: 0.16,
      borderColor: Colors.white.withValues(alpha: 0.35),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final modeChips = Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  ChoiceChip(
                    key: const ValueKey<String>('lesson_edit_mode_chip'),
                    label: const Text('Redigera'),
                    selected: !_lessonPreviewMode,
                    onSelected: !canSwitchModes
                        ? null
                        : (_) {
                            if (_lessonPreviewMode) {
                              unawaited(_setLessonPreviewMode(false));
                            }
                          },
                  ),
                  ChoiceChip(
                    key: const ValueKey<String>('lesson_preview_mode_chip'),
                    label: const Text('Förhandsgranska'),
                    selected: _lessonPreviewMode,
                    onSelected: !canSwitchModes
                        ? null
                        : (_) {
                            if (!_lessonPreviewMode) {
                              unawaited(_setLessonPreviewMode(true));
                            }
                          },
                  ),
                ],
              );
              final stackHeader = constraints.maxWidth < 720;
              if (stackHeader) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _lessonPreviewMode ? 'Förhandsgranskning' : 'Texteditor',
                      style: titleStyle,
                    ),
                    const SizedBox(height: 8),
                    modeChips,
                  ],
                );
              }

              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      _lessonPreviewMode ? 'Förhandsgranskning' : 'Texteditor',
                      style: titleStyle,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Flexible(
                    child: Align(
                      alignment: Alignment.topRight,
                      child: modeChips,
                    ),
                  ),
                ],
              );
            },
          ),
          gap12,
          Expanded(
            child: !hasSelectedEditorTarget
                ? _buildNoSelectedLessonState(context)
                : !isDocumentReady
                ? _buildLessonEditorBootShell(context)
                : _lessonPreviewMode
                ? _buildLessonPreviewMode(context)
                : _buildLessonContentEditor(context, expandEditor: true),
          ),
        ],
      ),
    );
  }

  Widget _buildNoSelectedLessonState(BuildContext context) {
    return Center(
      child: Text(
        'Välj en lektion för att redigera innehållet.',
        style: Theme.of(context).textTheme.bodyMedium,
        textAlign: TextAlign.center,
      ),
    );
  }

  Widget _buildNarrowLessonEditorSurface(
    BuildContext context, {
    required double editorHeight,
  }) {
    if (_selectedLessonId == null) {
      return SizedBox(
        height: editorHeight + 180,
        child: _buildNoSelectedLessonState(context),
      );
    }
    final isDocumentReady = _isSelectedLessonDocumentReady();
    if (!isDocumentReady) {
      return SizedBox(
        height: editorHeight + 180,
        child: _buildLessonEditorBootShell(context),
      );
    }
    if (_lessonPreviewMode) {
      return SizedBox(
        height: editorHeight + 180,
        child: _buildLessonPreviewMode(context),
      );
    }
    return _buildLessonContentEditor(context, editorHeight: editorHeight);
  }

  Widget _buildCourseCoverPicker(BuildContext context) {
    final theme = Theme.of(context);
    final titleStyle = theme.textTheme.titleSmall?.copyWith(
      fontWeight: FontWeight.w700,
    );
    final bodyStyle = theme.textTheme.bodySmall;
    final resolvedCoverUrl = _courseCoverPath;
    final renderSource = selectCourseCoverRenderSource(
      resolvedUrl: resolvedCoverUrl,
      localPreviewBytes: null,
    );
    final hasCover = renderSource != 'empty';
    final status = _coverPipelineState;
    final statusText = status == null ? null : _coverStatusLabel(status);
    final coverPipelineError = _coverPipelineError;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Kursbild', style: titleStyle),
        const SizedBox(height: 8),
        SizedBox(
          width: 140,
          height: 96,
          child: GlassCard(
            padding: EdgeInsets.zero,
            borderRadius: BorderRadius.circular(14),
            opacity: 0.16,
            borderColor: Colors.white.withValues(alpha: 0.28),
            child: Stack(
              children: [
                Positioned.fill(
                  child: LayoutBuilder(
                    builder: (context, constraints) {
                      if (SafeMedia.enabled) {
                        SafeMedia.markThumbnails();
                      }
                      const emptyState = Center(
                        child: Icon(Icons.image_outlined, size: 28),
                      );
                      _logCourseCoverRender(
                        source: renderSource,
                        resolvedUrl: resolvedCoverUrl,
                      );
                      if (renderSource == 'empty') {
                        return emptyState;
                      }

                      final cacheWidth = SafeMedia.cacheDimension(
                        context,
                        constraints.maxWidth,
                        max: 600,
                      );
                      final cacheHeight = SafeMedia.cacheDimension(
                        context,
                        constraints.maxHeight,
                        max: 600,
                      );

                      return Image.network(
                        resolvedCoverUrl!,
                        fit: BoxFit.cover,
                        filterQuality: SafeMedia.filterQuality(
                          full: FilterQuality.high,
                        ),
                        cacheWidth: cacheWidth,
                        cacheHeight: cacheHeight,
                        gaplessPlayback: true,
                        errorBuilder: (context, error, stackTrace) =>
                            emptyState,
                      );
                    },
                  ),
                ),
                if (_updatingCourseCover)
                  Positioned.fill(
                    child: Container(
                      color: Colors.black.withValues(alpha: 0.35),
                      child: const Center(
                        child: SizedBox(
                          width: 28,
                          height: 28,
                          child: CircularProgressIndicator(strokeWidth: 3),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 12,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            TextButton.icon(
              onPressed:
                  hasCover && !_updatingCourseCover && !_lessonPreviewMode
                  ? () => unawaited(_clearCourseCover())
                  : null,
              icon: const Icon(Icons.delete_outline),
              label: const Text('Ta bort kursbild'),
            ),
            if (_updatingCourseCover) ...[
              const Chip(
                label: Text('Uppdaterar...'),
                visualDensity: VisualDensity.compact,
                avatar: SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
              ),
            ],
          ],
        ),
        if (statusText != null) ...[
          const SizedBox(height: 6),
          Text(statusText, style: bodyStyle),
        ],
        if (coverPipelineError != null && coverPipelineError.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(
            coverPipelineError,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
        ],
        if (!_lessonPreviewMode && _selectedCourseId != null) ...[
          const SizedBox(height: 12),
          CoverUploadCard(
            courseId: _selectedCourseId,
            onCoverQueued: (courseId, mediaId) {
              _queueCoverUpload(courseId, mediaId);
            },
            onUploadError: (courseId, message) {
              if (!mounted || _selectedCourseId != courseId) return;
              setState(() {
                _coverPipelineError = message;
                _updatingCourseCover = false;
              });
            },
          ),
        ],
      ],
    );
  }

  Widget _buildCourseDescriptionEditor(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextField(
          controller: _courseDescriptionCtrl,
          readOnly: _lessonPreviewMode,
          minLines: 6,
          maxLines: 8,
          decoration: const InputDecoration(
            labelText: 'Beskrivning',
            alignLabelWithHint: true,
          ),
        ),
        const SizedBox(height: 10),
        Align(
          alignment: Alignment.centerRight,
          child: OutlinedButton.icon(
            key: const ValueKey<String>('course-public-content-save-button'),
            onPressed: _savingCoursePublicContent || _lessonPreviewMode
                ? null
                : _saveCoursePublicContent,
            icon: _savingCoursePublicContent
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.save_outlined),
            label: Text(
              _savingCoursePublicContent ? 'Sparar...' : 'Spara beskrivning',
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildCourseCoverAndDescriptionEditor(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final coverPicker = _buildCourseCoverPicker(context);
        final descriptionEditor = _buildCourseDescriptionEditor(context);
        if (constraints.maxWidth < 620) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [coverPicker, gap12, descriptionEditor],
          );
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(width: 280, child: coverPicker),
            gap16,
            Expanded(child: descriptionEditor),
          ],
        );
      },
    );
  }

  Widget _buildInvalidVideoPlaceholder(
    BuildContext context, {
    LessonVideoDisplayOrientation displayOrientation =
        LessonVideoDisplayOrientation.landscape,
  }) {
    final theme = Theme.of(context);
    return LessonVideoShell(
      displayOrientation: displayOrientation,
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: theme.colorScheme.surfaceContainerHighest,
          borderRadius: br16,
          border: Border.all(color: theme.colorScheme.outlineVariant),
        ),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.ondemand_video_outlined,
                color: theme.colorScheme.onSurfaceVariant,
              ),
              const SizedBox(height: 8),
              Text(
                'Video saknas eller stöds inte längre',
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _promptCreateLesson() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _lessonActionBusy) return;
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;
    setState(() => _lessonActionBusy = true);
    try {
      final nextPos = _lessons.isEmpty
          ? 1
          : _lessons
                    .map((lesson) => lesson.position)
                    .fold<int>(0, (a, b) => a > b ? a : b) +
                1;
      final lesson = await _runWithSpecialOfferDependencyConfirmation(
        ({confirmationHash}) => _studioRepo.createLessonStructure(
          courseId: courseId,
          lessonTitle: 'Ny lektion',
          position: nextPos,
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      if (!mounted) return;
      setState(() {
        _lessons = _sortByPosition(_mergeById(_lessons, [lesson]));
        _syncTreeBuildResultFromRawHierarchy();
        _expandLessonById(lesson.id);
        _setSelectedLessonId(lesson.id);
        _lessonMedia = <StudioLessonMediaItem>[];
        _lessonMediaLessonId = null;
        _mediaLoadError = null;
        _mediaStatus = null;
        _downloadStatus = null;
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'create_lesson',
        );
      });
      await _bootSelectedLesson();
      await _loadLessons(preserveSelection: true, mergeResults: true);
      final scheduleRefreshed = await _refreshCourseScheduleAfterStructure(
        courseId,
      );
      if (scheduleRefreshed && mounted && context.mounted) {
        final message = _lessonCreateSuccessMessage();
        if (message != null) showSnack(context, message);
      }
    } catch (e, stackTrace) {
      if (e is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showFriendlyErrorSnack('Kunde inte skapa lektion', e, stackTrace);
    } finally {
      if (mounted) setState(() => _lessonActionBusy = false);
    }
  }

  String? _lessonCreateSuccessMessage() {
    if (_courseScheduleLocked &&
        _courseDripMode != DripAuthoringMode.customLessonOffsets) {
      return _courseById(
        _selectedCourseId,
      )?.dripAuthoring.presentation.optional('lesson_created_with_schedule');
    }
    return 'Lektion skapad.';
  }

  Future<void> _removeLessonFromCourse(String id) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_lessonActionBusy) return;
    if (!mounted) return;
    final courseId = _selectedCourseId;
    if (courseId == null) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Ta bort från kursen?'),
        content: const Text(
          'Lektionen tas bort från den aktiva kursen. Historik och identitet sparas.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          GradientButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Ta bort från kursen'),
          ),
        ],
      ),
    );
    if (confirm != true) return;
    setState(() => _lessonActionBusy = true);
    try {
      await _runWithSpecialOfferDependencyConfirmation<void>(
        ({confirmationHash}) => _studioRepo.retireLesson(
          id,
          reason: 'studio_retire',
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      if (!mounted) return;
      setState(() {
        if (_selectedLessonId == id) {
          _setSelectedLessonId(null);
        }
      });
      await _loadLessons(preserveSelection: false);
      final scheduleRefreshed = await _refreshCourseScheduleAfterStructure(
        courseId,
      );
      if (scheduleRefreshed && mounted && context.mounted) {
        showSnack(context, 'Lektion borttagen från kursen.');
      }
    } catch (e, stackTrace) {
      if (e is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showSafeRemovalErrorSnack(
        'Kunde inte ta bort lektionen från kursen',
        e,
        stackTrace,
      );
    } finally {
      if (mounted) setState(() => _lessonActionBusy = false);
    }
  }

  Future<void> _promptCreateExercise(String lessonId) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_lessonActionBusy) return;
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;
    setState(() => _lessonActionBusy = true);
    try {
      final exercise = await _studioRepo.createLessonExercise(
        lessonId: lessonId,
        exerciseTitle: 'Ny övning',
      );
      if (!mounted) return;
      setState(() {
        final next = _sortExercisesByPosition([
          ..._exercisesForLesson(lessonId),
          exercise,
        ]);
        _lessonExercisesByLessonId[lessonId] = next;
        _syncTreeBuildResultFromRawHierarchy();
        _expandLessonById(lessonId);
        _selectedLessonId = lessonId;
        _setSelectedExerciseId(exercise.id);
        _exerciseMedia = <StudioExerciseMediaItem>[];
        _exerciseMediaExerciseId = exercise.id;
        _mediaLoadError = null;
        _mediaStatus = null;
        _downloadStatus = null;
        _resetLessonEditorBootValues(
          phase: _LessonEditorBootPhase.applyingLessonDocument,
          reason: 'create_exercise',
        );
      });
      await _bootSelectedLesson();
      if (mounted && context.mounted) {
        showSnack(context, 'Övning skapad.');
      }
    } catch (e, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte skapa övning', e, stackTrace);
    } finally {
      if (mounted) setState(() => _lessonActionBusy = false);
    }
  }

  Future<void> _removeExerciseFromCourse(String exerciseId) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_lessonActionBusy) return;
    final exercise = _exerciseById(exerciseId);
    if (exercise == null) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Ta bort från kursen?'),
        content: const Text(
          'Övningen tas bort från den aktiva kursen. Historik och identitet sparas.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          GradientButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Ta bort från kursen'),
          ),
        ],
      ),
    );
    if (confirm != true) return;
    setState(() => _lessonActionBusy = true);
    try {
      await _runWithSpecialOfferDependencyConfirmation<void>(
        ({confirmationHash}) => _studioRepo.retireLessonExercise(
          exerciseId,
          reason: 'studio_retire',
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      if (!mounted) return;
      setState(() {
        final remaining = _exercisesForLesson(
          exercise.lessonId,
        ).where((item) => item.id != exerciseId).toList(growable: false);
        _lessonExercisesByLessonId[exercise.lessonId] =
            _sortExercisesByPosition(remaining);
        _syncTreeBuildResultFromRawHierarchy();
        if (_selectedExerciseId == exerciseId) {
          _setSelectedExerciseId(null);
          _exerciseMedia = <StudioExerciseMediaItem>[];
          _exerciseMediaExerciseId = null;
          _resetLessonEditorBootValues(
            phase: _LessonEditorBootPhase.applyingLessonDocument,
            reason: 'delete_selected_exercise',
          );
        }
      });
      if (_selectedExerciseId == null &&
          _selectedLessonId == exercise.lessonId) {
        await _bootSelectedLesson();
      }
      if (mounted && context.mounted) {
        showSnack(context, 'Övning borttagen från kursen.');
      }
    } catch (e, stackTrace) {
      if (e is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showSafeRemovalErrorSnack(
        'Kunde inte ta bort övningen från kursen',
        e,
        stackTrace,
      );
    } finally {
      if (mounted) setState(() => _lessonActionBusy = false);
    }
  }

  String _suggestMediaDisplayName(String filename) {
    final trimmed = filename.trim();
    if (trimmed.isEmpty) return '';
    final questionIndex = trimmed.indexOf('?');
    final withoutQuery = questionIndex >= 0
        ? trimmed.substring(0, questionIndex)
        : trimmed;
    final segments = withoutQuery.split('/');
    final last = segments.isNotEmpty ? segments.last : withoutQuery;
    final parts = last.split('.');
    final stem = parts.length > 1
        ? parts.sublist(0, parts.length - 1).join('.')
        : last;
    return stem.replaceAll(RegExp(r'[_-]+'), ' ').trim();
  }

  Future<String?> _promptRequiredMediaDisplayName(String suggested) async {
    final controller = TextEditingController(text: suggested);
    String current = controller.text.trim();

    final result = await showDialog<String?>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setDialogState) => AlertDialog(
          title: const Text('Ge ljudet/videon ett namn'),
          content: TextField(
            controller: controller,
            autofocus: true,
            decoration: const InputDecoration(
              labelText: 'Namn',
              hintText: 'Till exempel: Introduktion',
            ),
            onChanged: (_) => setDialogState(() {
              current = controller.text.trim();
            }),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(null),
              child: const Text('Avbryt'),
            ),
            GradientButton(
              onPressed: current.isEmpty
                  ? null
                  : () => Navigator.of(dialogContext).pop(current),
              child: const Text('Fortsätt'),
            ),
          ],
        ),
      ),
    );

    controller.dispose();
    return result?.trim();
  }

  Future<void> _uploadExerciseMediaBytes({
    required String exerciseId,
    required Uint8List bytes,
    required String filename,
    required String contentType,
    required String mediaType,
  }) async {
    final token = _captureEditorToken();
    if (mounted) {
      setState(() => _mediaStatus = 'Laddar upp $filename...');
    }
    try {
      final uploaded = await _studioRepo.uploadExerciseMedia(
        exerciseId: exerciseId,
        data: bytes,
        filename: filename,
        contentType: contentType,
        mediaType: mediaType,
      );
      if (!mounted || !_isEditorTokenValid(token)) return;
      if (!_requireEditModeForMutation()) {
        return;
      }
      setState(() {
        final updated = [..._exerciseMedia];
        final index = updated.indexWhere(
          (item) => item.exerciseMediaId == uploaded.exerciseMediaId,
        );
        if (index >= 0) {
          updated[index] = uploaded;
        } else {
          updated.add(uploaded);
        }
        updated.sort((a, b) => a.position.compareTo(b.position));
        _exerciseMedia = updated;
        _exerciseMediaExerciseId = exerciseId;
      });

      final inserted = _insertMediaIntoExercise(uploaded, showSaveHint: false);
      final postInsertToken = inserted ? _captureEditorToken() : token;
      final saved = inserted
          ? await _saveLessonContent(showSuccessSnack: false)
          : false;
      if (!mounted ||
          !context.mounted ||
          !_isEditorTokenValid(postInsertToken)) {
        return;
      }
      setState(
        () => _mediaStatus = inserted
            ? (saved
                  ? 'Media uppladdat och sparat i övningen: $filename'
                  : 'Media uppladdat men inte sparat i övningen: $filename')
            : 'Media uppladdat till övningen: $filename',
      );
      showSnack(
        context,
        inserted
            ? (saved
                  ? 'Media infogat och sparat i övningen.'
                  : 'Media infogat men kunde inte sparas i övningen.')
            : 'Media uppladdat till övningen.',
      );
    } catch (error, stackTrace) {
      final message = AppFailure.from(error, stackTrace).message;
      if (mounted) {
        setState(() => _mediaStatus = 'Fel vid uppladdning: $message');
      }
      _showFriendlyErrorSnack(
        'Kunde inte ladda upp övningsmedia',
        error,
        stackTrace,
      );
    }
  }

  Future<void> _pickAndUploadWith(
    List<String> extensions, {
    String? acceptHint,
    required String mediaType,
  }) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final courseId = _selectedCourseId;
    final lessonId = _selectedLessonId;
    if (courseId == null || lessonId == null) {
      showSnack(context, 'Välj kurs och lektion innan du laddar upp.');
      return;
    }
    final exerciseId = _selectedExerciseId;

    Future<void> enqueue(
      String name,
      Uint8List bytes, {
      String? mimeType,
    }) async {
      if (!_requireEditModeForMutation()) {
        return;
      }
      final contentType = (mimeType?.isNotEmpty ?? false)
          ? mimeType!
          : _guessContentType(name);
      if (contentType == 'audio/wav' || contentType == 'audio/x-wav') {
        showSnack(
          context,
          'WAV-filer laddas upp via WAV-uppladdningen längre ned.',
        );
        return;
      }
      String? displayName;
      final lower = contentType.toLowerCase();
      if (lower.startsWith('audio/') || lower.startsWith('video/')) {
        displayName = await _promptRequiredMediaDisplayName(
          _suggestMediaDisplayName(name),
        );
        if (!_requireEditModeForMutation()) {
          return;
        }
        if (displayName == null) return;
        if (displayName.trim().isEmpty) {
          if (!mounted) return;
          showSnack(context, 'Namn krävs för ljud och video.');
          return;
        }
      }
      if (exerciseId != null) {
        await _uploadExerciseMediaBytes(
          exerciseId: exerciseId,
          bytes: bytes,
          filename: name,
          contentType: contentType,
          mediaType: mediaType,
        );
        return;
      }
      ref
          .read(studioUploadQueueProvider.notifier)
          .enqueueUpload(
            courseId: courseId,
            lessonId: lessonId,
            data: bytes,
            filename: name,
            displayName: displayName,
            contentType: contentType,
            mediaType: mediaType,
          );
      if (mounted) {
        setState(() => _mediaStatus = 'Köade $name');
      }
      if (mounted) {
        setState(() => _mediaStatus = 'Uppladdning pågår…');
      }
    }

    if (kIsWeb) {
      final picked = await web_picker.pickFilesFromHtml(
        allowedExtensions: extensions,
        allowMultiple: false,
        accept: acceptHint,
      );

      if (!mounted) return;
      if (!_requireEditModeForMutation()) {
        return;
      }

      debugPrint('Studio pick result (web): ${picked?.length ?? 0} files');
      if (picked == null || picked.isEmpty) {
        setState(() => _mediaStatus = 'Ingen fil vald.');
        return;
      }

      final file = picked[0];
      debugPrint(
        'Picked file name=${file.name} bytes=${file.bytes.length} mime=${file.mimeType}',
      );
      try {
        await enqueue(file.name, file.bytes, mimeType: file.mimeType);
      } catch (e, stackTrace) {
        if (kDebugMode) {
          debugPrint('enqueue failed for ${file.name}: $e\n$stackTrace');
        }
        final message = AppFailure.from(e, stackTrace).message;
        setState(() => _mediaStatus = 'Fel vid läsning av fil: $message');
        _showFriendlyErrorSnack('Kunde inte läsa filen', e, stackTrace);
      }
      return;
    }

    final typeGroup = fs.XTypeGroup(label: 'media', extensions: extensions);
    final file = await fs.openFile(acceptedTypeGroups: [typeGroup]);
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (file == null) {
      if (mounted) {
        setState(() => _mediaStatus = 'Ingen fil vald.');
      }
      return;
    }

    try {
      final bytes = await file.readAsBytes();
      await enqueue(file.name, bytes);
    } catch (e, stackTrace) {
      final message = AppFailure.from(e, stackTrace).message;
      if (mounted) {
        setState(() => _mediaStatus = 'Fel vid läsning av fil: $message');
      }
      _showFriendlyErrorSnack('Kunde inte läsa filen', e, stackTrace);
    }
  }

  Future<void> _handleMediaToolbarUpload(_UploadKind kind) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_selectedCourseId == null || _selectedLessonId == null) {
      showSnack(context, 'Välj kurs och lektion innan du laddar upp media.');
      return;
    }
    switch (kind) {
      case _UploadKind.image:
        await _uploadImageFromToolbar();
        break;
      case _UploadKind.video:
        await _pickAndUploadWith(
          const ['mp4', 'mov', 'm4v', 'webm', 'mkv'],
          acceptHint: 'video/*',
          mediaType: 'video',
        );
        break;
      case _UploadKind.audio:
        await _pickAndUploadWith(
          const ['mp3', 'm4a', 'aac'],
          acceptHint: 'audio/mpeg,audio/mp4,audio/aac',
          mediaType: 'audio',
        );
        break;
      case _UploadKind.pdf:
        await _pickAndUploadWith(
          const ['pdf'],
          acceptHint: 'application/pdf',
          mediaType: 'document',
        );
        break;
    }
  }

  String _guessContentType(String filename) {
    final segments = filename.toLowerCase().split('.');
    final ext = segments.length > 1 ? segments.last : '';
    switch (ext) {
      case 'png':
        return 'image/png';
      case 'jpg':
      case 'jpeg':
        return 'image/jpeg';
      case 'gif':
        return 'image/gif';
      case 'webp':
        return 'image/webp';
      case 'svg':
        return 'image/svg+xml';
      case 'heic':
        return 'image/heic';
      case 'mp4':
        return 'video/mp4';
      case 'mov':
        return 'video/quicktime';
      case 'm4v':
        return 'video/x-m4v';
      case 'webm':
        return 'video/webm';
      case 'mkv':
        return 'video/x-matroska';
      case 'mp3':
        return 'audio/mpeg';
      case 'wav':
        return 'audio/wav';
      case 'm4a':
        return 'audio/mp4';
      case 'aac':
        return 'audio/aac';
      case 'pdf':
        return 'application/pdf';
      default:
        return 'application/octet-stream';
    }
  }

  String _friendlyDioMessage(DioException error) {
    final status = error.response?.statusCode;
    if (status == 401) {
      return 'Sessionen verkar ha gått ut. Logga in igen och försök på nytt.';
    }
    if (status == 403) {
      return 'Du har inte behörighet att utföra den här åtgärden.';
    }
    if (status == 422) {
      return 'Vissa uppgifter saknas eller är ogiltiga. Kontrollera och försök igen.';
    }
    if (status != null && status >= 500) {
      return 'Serverfel. Försök igen senare.';
    }
    return 'Något gick fel. Försök igen.';
  }

  bool _isImageMedia(StudioLessonMediaItem media) {
    return media.mediaType == 'image';
  }

  bool _isDocumentMedia(StudioLessonMediaItem media) {
    return media.mediaType == 'document';
  }

  String _pipelineLabel(String state) {
    switch (state) {
      case 'uploaded':
        return 'Uppladdad • väntar på bearbetning';
      case 'processing':
        return 'Bearbetas';
      case 'ready':
        return 'Klar för uppspelning';
      case 'failed':
        return 'Bearbetning misslyckades';
      default:
        return 'Okänd status';
    }
  }

  String _mediaStatusLabel(String state) {
    switch (state) {
      case 'ready':
        return 'Klar';
      case 'failed':
        return 'Misslyckades';
      case 'checking':
        return 'Kontrolleras';
      case 'processing':
        return 'Bearbetas';
      default:
        return 'Status okänd';
    }
  }

  bool _isWavMedia(StudioLessonMediaItem media) {
    if (media.assetState == 'ready') {
      return false;
    }
    return media.mediaType == 'audio';
  }

  Future<void> _uploadImageFromToolbar() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final lessonId = _selectedLessonId;
    if (lessonId == null) {
      showSnack(context, 'Välj kurs och lektion innan du laddar upp media.');
      return;
    }
    final exerciseId = _selectedExerciseId;
    final token = _captureEditorToken();
    const extensions = ['png', 'jpg', 'jpeg', 'webp', 'svg'];

    Future<StudioLessonMediaItem> uploadImage(
      Uint8List bytes,
      String filename,
      String contentType,
    ) async {
      return _studioRepo.uploadLessonMedia(
        lessonId: lessonId,
        data: bytes,
        filename: filename,
        contentType: contentType,
        mediaType: 'image',
      );
    }

    Future<void> uploadBytes(Uint8List bytes, String filename) async {
      if (!_requireEditModeForMutation()) {
        return;
      }
      final contentType = _guessContentType(filename);
      if (mounted) {
        setState(() => _mediaStatus = 'Laddar upp $filename…');
      }
      try {
        if (exerciseId != null) {
          await _uploadExerciseMediaBytes(
            exerciseId: exerciseId,
            bytes: bytes,
            filename: filename,
            contentType: contentType,
            mediaType: 'image',
          );
          return;
        }
        final media = await uploadImage(bytes, filename, contentType);
        if (!_requireEditModeForMutation()) {
          return;
        }
        if (!mounted || !_isEditorTokenValid(token)) return;
        final previousMedia = List<StudioLessonMediaItem>.from(_lessonMedia);
        List<StudioLessonMediaItem> nextMedia = const <StudioLessonMediaItem>[];
        setState(() {
          final updated = [..._lessonMedia];
          final index = updated.indexWhere(
            (item) => item.lessonMediaId == media.lessonMediaId,
          );
          if (index >= 0) {
            updated[index] = media;
          } else {
            updated.add(media);
          }
          nextMedia = updated;
          _lessonMedia = updated;
        });
        _syncLessonMediaPreviewCache(
          previousMedia: previousMedia,
          nextMedia: nextMedia,
        );
        _invalidateCurrentLessonEditorMediaHydration(
          lessonId: lessonId,
          previousMedia: previousMedia,
          nextMedia: nextMedia,
        );
        final inserted = _insertImageIntoLesson(
          lessonMediaId: media.lessonMediaId,
        );
        if (!inserted) {
          setState(
            () => _mediaStatus = 'Bild finns redan i lektionen: $filename',
          );
          return;
        }
        final postInsertToken = _captureEditorToken();
        unawaited(_refreshLessonMediaSilently());
        final saved = await _saveLessonContent(showSuccessSnack: false);
        if (!mounted ||
            !context.mounted ||
            !_isEditorTokenValid(postInsertToken)) {
          return;
        }
        setState(
          () => _mediaStatus = saved
              ? 'Bild uppladdad och sparad: $filename'
              : 'Bild uppladdad men kunde inte sparas: $filename',
        );
        if (context.mounted) {
          showSnack(
            context,
            saved
                ? 'Bild infogad och sparad i lektionen.'
                : 'Bild infogad men kunde inte sparas i lektionen.',
          );
        }
      } catch (error, stackTrace) {
        final message = AppFailure.from(error, stackTrace).message;
        if (mounted) {
          setState(() => _mediaStatus = 'Fel vid uppladdning: $message');
        }
        _showFriendlyErrorSnack('Kunde inte ladda upp bild', error, stackTrace);
      }
    }

    if (kIsWeb) {
      final picked =
          await (widget.webImagePicker ?? web_picker.pickFilesFromHtml)(
            allowedExtensions: extensions,
            allowMultiple: false,
            accept: 'image/*',
          );

      if (!mounted || !_isEditorTokenValid(token)) return;
      if (!_requireEditModeForMutation()) {
        return;
      }

      if (picked == null || picked.isEmpty) {
        setState(() => _mediaStatus = 'Ingen bild vald.');
        return;
      }
      final file = picked[0];
      await uploadBytes(file.bytes, file.name);
      return;
    }

    const typeGroup = fs.XTypeGroup(label: 'images', extensions: extensions);
    final file = await fs.openFile(acceptedTypeGroups: [typeGroup]);
    if (!mounted || !_isEditorTokenValid(token)) return;
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (file == null) {
      if (mounted) {
        setState(() => _mediaStatus = 'Ingen bild vald.');
      }
      return;
    }

    try {
      final bytes = await file.readAsBytes();
      if (!mounted || !_isEditorTokenValid(token)) return;
      await uploadBytes(bytes, file.name);
    } catch (error, stackTrace) {
      final message = AppFailure.from(error, stackTrace).message;
      if (mounted) {
        setState(() => _mediaStatus = 'Fel vid uppladdning: $message');
      }
      _showFriendlyErrorSnack('Kunde inte ladda upp bild', error, stackTrace);
    }
  }

  int? _clampedLessonDocumentInsertionIndex(
    int? index,
    LessonDocument document,
  ) {
    if (index == null) return null;
    return index.clamp(0, document.blocks.length).toInt();
  }

  void _rememberLessonDocumentInsertionIndex(int index) {
    _lessonDocumentInsertionIndex = _clampedLessonDocumentInsertionIndex(
      index,
      _lessonEditorController.currentDocument ?? _lessonDocument,
    );
  }

  void _insertMediaBlockIntoDocument({
    required String mediaType,
    String? lessonMediaId,
    String? exerciseMediaId,
  }) {
    final inserted = _lessonEditorController.insertMediaBlock(
      mediaType: mediaType,
      lessonMediaId: lessonMediaId,
      exerciseMediaId: exerciseMediaId,
    );
    if (inserted) {
      _lessonDocumentInsertionIndex = 1;
    }
  }

  bool _insertImageIntoLesson({String? lessonMediaId}) {
    if (!_requireEditModeForMutation()) {
      return false;
    }
    if (lessonMediaId == null || lessonMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Bild saknar media-ID och kan inte bäddas in.');
      }
      return false;
    }
    if (_lessonAlreadyContainsMediaId(lessonMediaId)) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media finns redan i lektionen.');
      }
      return false;
    }
    _insertMediaBlockIntoDocument(
      mediaType: 'image',
      lessonMediaId: lessonMediaId,
    );
    return true;
  }

  void _insertVideoIntoLesson({required String lessonMediaId}) {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (lessonMediaId.isEmpty) return;
    _insertMediaBlockIntoDocument(
      mediaType: 'video',
      lessonMediaId: lessonMediaId,
    );
  }

  void _insertAudioIntoLesson({required String lessonMediaId}) {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (lessonMediaId.isEmpty) return;
    _insertMediaBlockIntoDocument(
      mediaType: 'audio',
      lessonMediaId: lessonMediaId,
    );
  }

  void _insertDocumentIntoLesson({required String lessonMediaId}) {
    if (!_requireEditModeForMutation()) {
      return;
    }
    _insertMediaBlockIntoDocument(
      mediaType: 'document',
      lessonMediaId: lessonMediaId,
    );
  }

  bool _insertMediaIntoLesson(
    StudioLessonMediaItem media, {
    bool showSaveHint = true,
  }) {
    if (!_requireEditModeForMutation()) {
      return false;
    }
    final kind = media.mediaType;
    final lessonMediaId = media.lessonMediaId;
    if (lessonMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media saknar ID och kan inte bäddas in.');
      }
      return false;
    }
    if (_lessonAlreadyContainsMediaId(lessonMediaId)) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media finns redan i lektionen.');
      }
      return false;
    }
    if (!_canInsertLessonMedia(media)) {
      if (mounted && context.mounted) {
        showSnack(
          context,
          'Mediet kan inte bäddas in eftersom det inte är redo i editorn.',
        );
      }
      return false;
    }
    debugPrint(
      '[CourseEditor] insert media kind=$kind lessonMediaId=$lessonMediaId',
    );
    if (_isImageMedia(media) || kind == 'image') {
      final inserted = _insertImageIntoLesson(lessonMediaId: lessonMediaId);
      if (!inserted) {
        return false;
      }
      if (mounted && context.mounted) {
        showSnack(
          context,
          showSaveHint
              ? 'Bild infogad i lektionen. Kom ihåg att spara.'
              : 'Bild infogad i lektionen.',
        );
      }
      return true;
    }
    if (_isDocumentMedia(media)) {
      _insertDocumentIntoLesson(lessonMediaId: lessonMediaId);
      if (mounted && context.mounted) {
        showSnack(
          context,
          showSaveHint
              ? 'PDF-länk infogad i lektionen. Kom ihåg att spara.'
              : 'PDF-länk infogad i lektionen.',
        );
      }
      return true;
    }
    if (_isVideoMedia(media)) {
      _insertVideoIntoLesson(lessonMediaId: lessonMediaId);
      if (mounted && context.mounted) {
        showSnack(
          context,
          showSaveHint
              ? 'Video infogad i lektionen. Kom ihåg att spara.'
              : 'Video infogad i lektionen.',
        );
      }
      return true;
    }
    _insertAudioIntoLesson(lessonMediaId: lessonMediaId);
    if (mounted && context.mounted) {
      showSnack(
        context,
        showSaveHint
            ? 'Ljud infogat i lektionen. Kom ihåg att spara.'
            : 'Ljud infogat i lektionen.',
      );
    }
    return true;
  }

  bool _insertMediaIntoExercise(
    StudioExerciseMediaItem media, {
    bool showSaveHint = true,
  }) {
    if (!_requireEditModeForMutation()) {
      return false;
    }
    final kind = media.mediaType;
    final exerciseMediaId = media.exerciseMediaId;
    if (exerciseMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media saknar ID och kan inte bäddas in.');
      }
      return false;
    }
    if (_exerciseAlreadyContainsMediaId(exerciseMediaId)) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media finns redan i övningen.');
      }
      return false;
    }
    _insertMediaBlockIntoDocument(
      mediaType: kind,
      exerciseMediaId: exerciseMediaId,
    );
    if (mounted && context.mounted) {
      showSnack(
        context,
        showSaveHint
            ? 'Media infogat i övningen. Kom ihåg att spara.'
            : 'Media infogat i övningen.',
      );
    }
    return true;
  }

  String _coverStatusLabel(String state) {
    switch (state) {
      case 'uploaded':
        return 'Uppladdad. Bearbetas…';
      case 'processing':
        return 'Bearbetas…';
      case 'ready':
        return 'Kursbilden är klar.';
      case 'failed':
        return 'Bearbetningen misslyckades.';
      default:
        return 'Status okänd.';
    }
  }

  void _queueCoverUpload(String courseId, String mediaId) {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (!mounted) {
      return;
    }
    if (courseId.isEmpty) {
      if (context.mounted) {
        showSnack(
          context,
          'Spara kursen först för att kunna ladda upp kursbild.',
        );
      }
      return;
    }
    if (_selectedCourseId != courseId) {
      return;
    }
    final requestId = _beginCoverAction(courseId: courseId);
    setState(() {
      _coverPipelineMediaId = mediaId;
      _coverPipelineState = 'uploaded';
      _coverPipelineError = null;
      _updatingCourseCover = true;
    });
    _startCoverPolling(mediaId, requestId: requestId);
  }

  void _startCoverPolling(String mediaId, {required int requestId}) {
    _coverPollTimer?.cancel();
    _coverPollAttempts = 0;
    _coverPollStartedAt = DateTime.now();
    _coverPollRequestId = requestId;
    _coverPollTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      _pollCoverStatus(mediaId, requestId: requestId);
    });
    _pollCoverStatus(mediaId, requestId: requestId);
  }

  void _endCoverPollingWithError(String message, {required int requestId}) {
    if (_coverPollRequestId != requestId) return;
    _coverPollTimer?.cancel();
    _coverPollTimer = null;
    if (!mounted) return;
    setState(() {
      _updatingCourseCover = false;
      _coverPipelineState = 'failed';
      _coverPipelineError = message;
    });
  }

  Future<void> _pollCoverStatus(
    String mediaId, {
    required int requestId,
  }) async {
    if (_lessonPreviewMode) {
      return;
    }
    if (_coverPollRequestId != requestId) return;
    if (_coverPollAttempts >= _coverStatusMaxAttempts) {
      _endCoverPollingWithError(
        'Bearbetningen tog för lång tid. Försök igen.',
        requestId: requestId,
      );
      return;
    }
    final startedAt = _coverPollStartedAt;
    if (startedAt != null &&
        DateTime.now().difference(startedAt) > _coverStatusTimeout) {
      _endCoverPollingWithError(
        'Bearbetningen tog för lång tid. Försök igen.',
        requestId: requestId,
      );
      return;
    }
    _coverPollAttempts += 1;
    try {
      final courseId = _coverActionCourseId ?? _selectedCourseId;
      if (courseId == null || courseId.isEmpty) {
        _endCoverPollingWithError(
          'Spara kursen först för att kunna ladda upp kursbild.',
          requestId: requestId,
        );
        return;
      }
      final repo = ref.read(mediaPipelineRepositoryProvider);
      final status = await repo.fetchStatus(mediaId);
      if (_lessonPreviewMode) {
        return;
      }
      if (!mounted || _coverPollRequestId != requestId) return;
      if (_coverActionCourseId != null &&
          _coverActionCourseId != _selectedCourseId) {
        return;
      }
      setState(() {
        _coverPipelineState = status.state;
        _coverPipelineError = status.errorMessage;
      });
      if (status.state == 'ready') {
        if (_lessonPreviewMode) {
          return;
        }
        _coverPollTimer?.cancel();
        _coverPollTimer = null;
        final patch = <String, Object?>{'cover_media_id': mediaId};
        _logCourseMetaPatchPayload(courseId: courseId, patch: patch);
        final updated = await _studioRepo.updateCourse(courseId, patch);
        if (!mounted || _coverPollRequestId != requestId) return;
        if (_selectedCourseId != courseId) return;
        _logCourseMetaPatchResponse(courseId: courseId, response: updated);
        setState(() {
          _courses = _courses
              .map((course) => course.id == courseId ? updated : course)
              .toList();
          _coverPipelineState = updated.cover?.state ?? status.state;
          _coverPipelineError = null;
        });
        ref.invalidate(myCoursesProvider);
        ref.invalidate(studioCoursesProvider);
        ref.invalidate(landing.popularCoursesProvider);
        ref.invalidate(coursesProvider);
        await _loadCourseMeta();
        if (!mounted) return;
        if (!context.mounted) return;
        setState(() => _updatingCourseCover = false);
        showSnack(context, 'Kursbilden är klar.');
      } else if (status.state == 'failed') {
        _coverPollTimer?.cancel();
        _coverPollTimer = null;
        if (mounted) {
          setState(() => _updatingCourseCover = false);
        }
        if (!mounted) return;
        if (!context.mounted) return;
        showSnack(context, 'Bearbetningen misslyckades.');
      }
    } catch (e) {
      _endCoverPollingWithError(
        'Kunde inte uppdatera kursbilden. Försök igen.',
        requestId: requestId,
      );
    }
  }

  Future<void> _clearCourseCover() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_updatingCourseCover) return;
    final courseId = _selectedCourseId;
    if (courseId == null) return;
    var resumePolling = false;
    final previousMediaId = _coverPipelineMediaId;
    final previousState = _coverPipelineState;
    final previousError = _coverPipelineError;

    _coverPollTimer?.cancel();
    _coverPollTimer = null;

    if (mounted) {
      setState(() {
        _updatingCourseCover = true;
        _coverPipelineMediaId = null;
        _coverPipelineState = null;
        _coverPipelineError = null;
      });
    }

    try {
      final repo = ref.read(mediaPipelineRepositoryProvider);
      await repo.clearCourseCover(courseId);
      await _loadCourseMeta();
      if (!mounted) return;
      if (!context.mounted) return;
      showSnack(context, 'Kursbild borttagen.');
    } catch (e, stackTrace) {
      if (!mounted) return;
      setState(() {
        _coverPipelineMediaId = previousMediaId;
        _coverPipelineState = previousState;
        _coverPipelineError = previousError;
      });
      if (previousMediaId != null &&
          previousState != null &&
          previousState != 'ready' &&
          previousState != 'failed') {
        resumePolling = true;
        final requestId = _beginCoverAction(courseId: courseId);
        setState(() => _updatingCourseCover = true);
        _startCoverPolling(previousMediaId, requestId: requestId);
      }
      _showFriendlyErrorSnack('Kunde inte uppdatera kursbild', e, stackTrace);
    } finally {
      if (mounted && !resumePolling) {
        setState(() => _updatingCourseCover = false);
      }
    }
  }

  void _onUploadQueueChanged(List<UploadJob>? previous, List<UploadJob> next) {
    if (!mounted) return;
    final lessonId = _selectedLessonId;
    var successTransitions = 0;
    var processingTransitions = 0;
    var failedTransitions = 0;
    for (final job in next) {
      final old = _findJob(previous, job.id);
      if (job.status == UploadJobStatus.success &&
          old?.status != UploadJobStatus.success) {
        successTransitions += 1;
      } else if (job.status == UploadJobStatus.processing &&
          old?.status != UploadJobStatus.processing) {
        processingTransitions += 1;
      } else if (job.status == UploadJobStatus.failed &&
          old?.status != UploadJobStatus.failed) {
        failedTransitions += 1;
      }
    }
    _logCourseEditorLifecycle(
      'course_editor.upload_queue_update_observed',
      <String, Object?>{
        'previous_job_count': previous?.length ?? 0,
        'next_job_count': next.length,
        'selected_lesson_job_count': lessonId == null
            ? 0
            : next.where((job) => job.lessonId == lessonId).length,
        'success_transition_count': successTransitions,
        'processing_transition_count': processingTransitions,
        'failed_transition_count': failedTransitions,
        'session_reset_as_consequence': false,
        ..._courseEditorLifecycleFields(),
      },
    );
    for (final job in next) {
      final old = _findJob(previous, job.id);
      if (job.status == UploadJobStatus.success &&
          old?.status != UploadJobStatus.success) {
        if (lessonId != null && job.lessonId == lessonId) {
          unawaited(_afterUploadSuccess(job));
        } else {
          _lessonsNeedingRefresh.add(job.lessonId);
          if (context.mounted) {
            showSnack(
              context,
              'Media uppladdad i en annan lektion. Byt lektion för att uppdatera.',
            );
          }
        }
      } else if (job.status == UploadJobStatus.processing &&
          old?.status != UploadJobStatus.processing) {
        if (lessonId != null && job.lessonId == lessonId) {
          unawaited(_loadLessonMedia());
          final audioStatus = mediaPipelineProgressLabel(
            assetState: job.uploadedMedia?.state ?? 'processing',
            pipelineStage: job.uploadedMedia?.pipelineStage,
          );
          setState(
            () => _mediaStatus = job.mediaType == 'audio'
                ? '${audioStatus ?? 'Väntar på status'}: ${job.filename}'
                : 'Media uppladdad - bearbetas: ${job.filename}',
          );
        } else {
          _lessonsNeedingRefresh.add(job.lessonId);
        }
      } else if (job.status == UploadJobStatus.failed &&
          old?.status != UploadJobStatus.failed) {
        if (lessonId != null && job.lessonId == lessonId) {
          final detail = job.error?.trim();
          final suffix = detail == null || detail.isEmpty ? '' : ' ($detail)';
          if (context.mounted) {
            showSnack(
              context,
              'Uppladdning misslyckades: ${job.filename}$suffix',
            );
          }
          setState(
            () => _mediaStatus =
                'Uppladdning misslyckades: ${job.filename}$suffix',
          );
        } else {
          _lessonsNeedingRefresh.add(job.lessonId);
        }
      }
    }
  }

  Future<void> _afterUploadSuccess(UploadJob job) async {
    if (job.lessonId != _selectedLessonId) {
      _lessonsNeedingRefresh.add(job.lessonId);
      return;
    }
    if (_lessonPreviewMode) {
      await _loadLessonMedia();
      if (!mounted || job.lessonId != _selectedLessonId) return;
      if (context.mounted) {
        showSnack(
          context,
          'Media uppladdad. Växla till Redigera för att infoga och spara.',
        );
      }
      setState(() => _mediaStatus = 'Media uppladdad: ${job.filename}');
      return;
    }
    final authoritativeUpload = job.uploadedMedia;
    final authoritativeUploadId = authoritativeUpload?.lessonMediaId;
    if (authoritativeUpload == null ||
        authoritativeUploadId == null ||
        authoritativeUploadId.isEmpty) {
      if (context.mounted) {
        showSnack(
          context,
          'Uppladdningen saknade kanonisk mediaidentitet. Uppdatera listan.',
        );
      }
      if (mounted) {
        setState(
          () => _mediaStatus =
              'Uppladdning klar men kanonisk media saknas: ${job.filename}',
        );
      }
      return;
    }

    final token = _captureEditorToken();
    await _loadLessonMedia();
    if (!mounted || !_isEditorTokenValid(token)) return;
    if (!_requireEditModeForMutation()) {
      return;
    }
    StudioLessonMediaItem? uploaded;
    for (final media in _lessonMedia) {
      if (media.lessonMediaId == authoritativeUploadId) {
        uploaded = media;
        break;
      }
    }

    if (uploaded == null) {
      if (context.mounted) {
        showSnack(
          context,
          'Uppladdningen är klar men media saknas i lektionens sparade medialista.',
        );
      }
      if (mounted) {
        setState(
          () => _mediaStatus =
              'Uppladdning klar men sparad medialista saknar media: ${job.filename}',
        );
      }
      return;
    }

    final mediaType = authoritativeUpload.mediaType;
    final requiresAuthoritativeReadiness =
        mediaType == 'video' || mediaType == 'audio' || mediaType == 'image';
    if (requiresAuthoritativeReadiness) {
      await ref.read(lessonMediaPreviewCacheProvider).prefetch([
        authoritativeUploadId,
      ]);
      if (!mounted || !_isEditorTokenValid(token)) return;
      if (!_requireEditModeForMutation()) {
        return;
      }
      setState(() {});
    }

    if (mediaType == 'video') {
      final placements = await _studioRepo.fetchLessonMediaPlacements([
        authoritativeUploadId,
      ]);
      if (!mounted || !_isEditorTokenValid(token)) return;
      if (!_requireEditModeForMutation()) {
        return;
      }
      uploaded = null;
      for (final placement in placements) {
        if (placement.lessonMediaId == authoritativeUploadId) {
          uploaded = placement;
          break;
        }
      }
      if (uploaded == null || !uploaded.hasReadyResolvedMedia) {
        if (context.mounted) {
          showSnack(
            context,
            'Video uppladdad och bearbetas. Den kan infogas nÃ¤r den Ã¤r klar.',
          );
        }
        if (mounted) {
          setState(
            () =>
                _mediaStatus = 'Video uppladdad och bearbetas: ${job.filename}',
          );
        }
        return;
      }
    }

    var inserted = false;
    if (mediaType == 'video' ||
        mediaType == 'audio' ||
        mediaType == 'image' ||
        mediaType == 'document') {
      inserted = _insertMediaIntoLesson(uploaded, showSaveHint: false);
    }
    final postInsertToken = inserted ? _captureEditorToken() : token;

    final saved = inserted
        ? await _saveLessonContent(showSuccessSnack: false)
        : false;

    if (!mounted || !context.mounted || !_isEditorTokenValid(postInsertToken)) {
      return;
    }
    final message = inserted
        ? (saved
              ? 'Media infogat och sparat i lektionen.'
              : 'Media infogat men kunde inte sparas i lektionen.')
        : 'Media uppladdad: ${job.filename}';
    showSnack(context, message);
    if (mounted) {
      setState(
        () => _mediaStatus = inserted
            ? (saved
                  ? 'Media uppladdad och sparad: ${job.filename}'
                  : 'Media uppladdad men inte sparad: ${job.filename}')
            : 'Media uppladdad: ${job.filename}',
      );
    }
  }

  UploadJob? _findJob(List<UploadJob>? jobs, String id) {
    if (jobs == null) return null;
    for (final job in jobs) {
      if (job.id == id) return job;
    }
    return null;
  }

  Widget _buildUploadJobCard(UploadJob job) {
    final queue = ref.read(studioUploadQueueProvider.notifier);
    final theme = Theme.of(context);
    final status = job.status;
    final now = DateTime.now();
    final kind = _kindForContentType(job.contentType);
    final icon = _iconForMedia(kind);

    String statusText;
    Color? statusColor;
    Widget? progress;
    Widget leadingIcon = Icon(icon, size: 32);
    final actions = <Widget>[];

    switch (status) {
      case UploadJobStatus.uploading:
        final percent = (job.progress * 100)
            .clamp(0.0, 100.0)
            .toStringAsFixed(0);
        statusText = 'Laddar upp $percent%';
        progress = LinearProgressIndicator(value: job.progress.clamp(0, 1));
        leadingIcon = SizedBox(
          width: 32,
          height: 32,
          child: CircularProgressIndicator(
            value: job.progress.clamp(0.0, 1.0),
            strokeWidth: 3,
          ),
        );
        actions.add(
          TextButton.icon(
            onPressed: _lessonPreviewMode
                ? null
                : () => queue.cancelUpload(job.id),
            icon: const Icon(Icons.cancel_outlined),
            label: const Text('Avbryt'),
          ),
        );
        break;
      case UploadJobStatus.processing:
        statusText = job.mediaType == 'audio'
            ? mediaPipelineProgressLabel(
                    assetState: job.uploadedMedia?.state ?? 'processing',
                    pipelineStage: job.uploadedMedia?.pipelineStage,
                  ) ??
                  'Väntar på status'
            : 'Uppladdning klar - bearbetas';
        statusColor = theme.colorScheme.secondary;
        leadingIcon = SizedBox(
          width: 32,
          height: 32,
          child: CircularProgressIndicator(
            strokeWidth: 3,
            valueColor: AlwaysStoppedAnimation<Color>(
              theme.colorScheme.secondary,
            ),
          ),
        );
        break;
      case UploadJobStatus.pending:
        final scheduledAt = job.scheduledAt;
        if (scheduledAt != null && scheduledAt.isAfter(now)) {
          final rawRemaining = scheduledAt.difference(now).inSeconds;
          final remaining = rawRemaining <= 0 ? 1 : rawRemaining;
          statusText = 'Försök igen om ${remaining}s';
        } else {
          statusText = 'Köad';
        }
        leadingIcon = SizedBox(
          width: 32,
          height: 32,
          child: CircularProgressIndicator(
            strokeWidth: 3,
            valueColor: AlwaysStoppedAnimation<Color>(
              theme.colorScheme.primary,
            ),
          ),
        );
        actions.add(
          TextButton.icon(
            onPressed: _lessonPreviewMode
                ? null
                : () => queue.cancelUpload(job.id),
            icon: const Icon(Icons.cancel_outlined),
            label: const Text('Avbryt'),
          ),
        );
        break;
      case UploadJobStatus.failed:
        final terminalPipelineFailure =
            job.uploadedMedia?.isFailedPipelineState == true;
        statusText = terminalPipelineFailure
            ? mediaPipelineProgressLabel(
                    assetState: job.uploadedMedia?.state ?? 'failed',
                    pipelineStage: job.uploadedMedia?.pipelineStage,
                  ) ??
                  'Misslyckades'
            : job.error ?? 'Uppladdningen misslyckades';
        statusColor = theme.colorScheme.error;
        actions.add(
          TextButton.icon(
            onPressed: _lessonPreviewMode || terminalPipelineFailure
                ? null
                : () => queue.retryUpload(job.id),
            icon: const Icon(Icons.refresh),
            label: const Text('Försök igen'),
          ),
        );
        actions.add(
          IconButton(
            tooltip: 'Rensa',
            icon: const Icon(Icons.clear),
            onPressed: _lessonPreviewMode
                ? null
                : () => queue.removeJob(job.id),
          ),
        );
        break;
      case UploadJobStatus.cancelled:
        statusText = job.error ?? 'Avbruten';
        statusColor = theme.colorScheme.outline;
        actions.add(
          IconButton(
            tooltip: 'Rensa',
            icon: const Icon(Icons.clear),
            onPressed: _lessonPreviewMode
                ? null
                : () => queue.removeJob(job.id),
          ),
        );
        break;
      case UploadJobStatus.success:
        statusText = 'Uppladdning klar';
        statusColor = theme.colorScheme.secondary;
        actions.add(
          IconButton(
            tooltip: 'Rensa',
            icon: const Icon(Icons.check_circle_outline),
            onPressed: _lessonPreviewMode
                ? null
                : () => queue.removeJob(job.id),
          ),
        );
        break;
    }

    final attemptInfo =
        'Försök ${job.attempts}/${job.maxAttempts} • ${job.createdAt.toLocal()}';

    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: GlassCard(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        borderRadius: BorderRadius.circular(16),
        opacity: 0.16,
        borderColor: Colors.white.withValues(alpha: 0.28),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                leadingIcon,
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    job.filename,
                    style: theme.textTheme.titleMedium,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                if (actions.isNotEmpty)
                  TooltipVisibility(
                    visible: false,
                    child: Wrap(
                      spacing: 8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: actions,
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              statusText,
              style: theme.textTheme.bodyMedium?.copyWith(color: statusColor),
            ),
            const SizedBox(height: 4),
            Text(attemptInfo, style: theme.textTheme.labelSmall),
            if (progress != null) ...[const SizedBox(height: 8), progress],
          ],
        ),
      ),
    );
  }

  Future<void> _downloadMedia(StudioLessonMediaItem media) async {
    if (_downloadingMedia) return;
    if (_isWavMedia(media)) {
      return;
    }
    final name = _fileNameFromMedia(media);

    final resolved = await _resolveLessonMediaDeliveryUrlForMedia(media);
    if (!mounted) return;
    if (resolved == null || resolved.isEmpty) {
      setState(() => _downloadStatus = 'Ladda ner stöds inte för detta media.');
      if (context.mounted) {
        showSnack(context, 'Kunde inte hämta leveranslänk för mediet.');
      }
      return;
    }

    if (kIsWeb) {
      setState(() => _downloadStatus = 'Öppnar fil i ny flik…');
      if (context.mounted) {
        showSnack(context, 'Media öppnas i en ny flik.');
      }
      unawaited(launchUrlString(resolved));
      if (!mounted) return;
      setState(() => _downloadStatus = null);
      return;
    }

    setState(() {
      _downloadingMedia = true;
      _downloadStatus = 'Hämtar $name…';
    });
    try {
      final response = await Dio().get<List<int>>(
        resolved,
        options: Options(responseType: ResponseType.bytes),
      );
      final responseBytes = response.data;
      if (responseBytes == null || responseBytes.isEmpty) {
        throw StateError('Tomt svar från medieleverans.');
      }
      final bytes = Uint8List.fromList(responseBytes);
      final location = await fs.getSaveLocation(suggestedName: name);
      if (location == null) {
        if (mounted) {
          setState(() {
            _downloadingMedia = false;
            _downloadStatus = 'Hämtning avbruten.';
          });
        }
        return;
      }
      final file = fs.XFile.fromData(
        bytes,
        mimeType: _mimeForKind(media.mediaType),
        name: name,
      );
      await file.saveTo(location.path);
      if (mounted) {
        setState(() {
          _downloadingMedia = false;
          _downloadStatus = 'Sparad till ${location.path}';
        });
      }
      if (mounted && context.mounted) {
        showSnack(context, 'Media sparad till ${location.path}');
      }
    } catch (e, stackTrace) {
      final failure = AppFailure.from(e, stackTrace);
      if (mounted) {
        setState(() {
          _downloadingMedia = false;
          _downloadStatus = 'Fel vid hämtning: ${failure.message}';
        });
      }
      _showFriendlyErrorSnack('Kunde inte hämta media', e, stackTrace);
    }
  }

  String _fileNameFromMedia(StudioLessonMediaItem media) {
    return 'media_${media.lessonMediaId}';
  }

  String _mimeForKind(String? kind) {
    switch (kind) {
      case 'image':
        return 'image/*';
      case 'video':
        return 'video/*';
      case 'audio':
        return 'audio/*';
      case 'document':
      case 'pdf':
        return 'application/pdf';
      default:
        return 'application/octet-stream';
    }
  }

  String _kindForContentType(String contentType) {
    if (contentType.startsWith('image/')) return 'image';
    if (contentType.startsWith('video/')) return 'video';
    if (contentType.startsWith('audio/')) return 'audio';
    if (contentType == 'application/pdf') return 'pdf';
    return 'other';
  }

  IconData _iconForMedia(String? kind) {
    switch (kind) {
      case 'image':
        return Icons.image_outlined;
      case 'video':
        return Icons.movie_creation_outlined;
      case 'audio':
        return Icons.audiotrack_outlined;
      case 'document':
      case 'pdf':
        return Icons.picture_as_pdf_outlined;
      default:
        return Icons.insert_drive_file_outlined;
    }
  }

  Future<void> _showVideoPreviewSheet(
    StudioLessonMediaItem media, {
    required String? mediaUrl,
  }) async {
    if (!mounted || !context.mounted) return;
    final fileName = _fileNameFromMedia(media);
    final displayOrientation =
        media.displayOrientation ?? LessonVideoDisplayOrientation.landscape;
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (sheetContext) {
        final padding = EdgeInsets.fromLTRB(
          16,
          20,
          16,
          16 + MediaQuery.of(sheetContext).viewPadding.bottom,
        );
        return SafeArea(
          child: SingleChildScrollView(
            padding: padding,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                LessonVideoConstrainedShell(
                  displayOrientation: displayOrientation,
                  child: mediaUrl == null
                      ? _buildInvalidVideoPlaceholder(
                          sheetContext,
                          displayOrientation: displayOrientation,
                        )
                      : AveliLessonMediaPlayer(
                          mediaUrl: mediaUrl,
                          title: fileName,
                          kind: 'video',
                          playbackIdentity: lessonMediaPlaybackIdentity(media),
                          displayOrientation: displayOrientation,
                          mediaPlaybackDomain:
                              MediaPlaybackDomain.editorPreviewMedia,
                        ),
                ),
                const SizedBox(height: 8),
                Text(
                  fileName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(sheetContext).textTheme.titleMedium,
                ),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton.icon(
                    onPressed: _downloadingMedia
                        ? null
                        : () => _downloadMedia(media),
                    icon: Icon(
                      _downloadingMedia
                          ? Icons.downloading_outlined
                          : Icons.download_outlined,
                    ),
                    label: Text(
                      _downloadingMedia ? 'Hämtar...' : 'Ladda ner original',
                    ),
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Future<void> _showAudioPreviewSheet(
    StudioLessonMediaItem media, {
    required String mediaUrl,
  }) async {
    if (!mounted || !context.mounted) return;
    final fileName = _fileNameFromMedia(media);
    await showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (sheetContext) {
        final padding = EdgeInsets.fromLTRB(
          16,
          20,
          16,
          16 + MediaQuery.of(sheetContext).viewPadding.bottom,
        );
        return SafeArea(
          child: SingleChildScrollView(
            padding: padding,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                AveliLessonMediaPlayer(
                  mediaUrl: mediaUrl,
                  title: fileName,
                  kind: 'audio',
                  mediaPlaybackDomain: MediaPlaybackDomain.editorPreviewMedia,
                ),
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton.icon(
                    onPressed: _downloadingMedia
                        ? null
                        : () => _downloadMedia(media),
                    icon: Icon(
                      _downloadingMedia
                          ? Icons.downloading_outlined
                          : Icons.download_outlined,
                    ),
                    label: Text(
                      _downloadingMedia ? 'Hämtar...' : 'Ladda ner original',
                    ),
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Future<void> _previewMedia(StudioLessonMediaItem media) async {
    final kind = media.mediaType;
    final lessonMediaId = media.lessonMediaId;
    if (_isWavMedia(media)) {
      return;
    }

    String? url;
    if (kind == 'image' || kind == 'video') {
      url = await _resolveLessonMediaPreviewUrlForMedia(media);
      if (mounted) {
        setState(() {});
      }
    } else {
      url = await _resolveLessonMediaDeliveryUrlForMedia(media);
    }
    final previewStatus = _previewStatusForMedia(media);
    if (!mounted) return;
    if (kind == 'image' && url != null) {
      await showDialog<void>(
        context: context,
        builder: (context) => Dialog(
          insetPadding: const EdgeInsets.all(24),
          child: InteractiveViewer(
            child: Image.network(url!, fit: BoxFit.contain),
          ),
        ),
      );
    } else if (url != null && kind == 'audio') {
      await _showAudioPreviewSheet(media, mediaUrl: url);
    } else if (url != null && kind == 'video') {
      await _showVideoPreviewSheet(media, mediaUrl: url);
    } else {
      final shouldLogUnresolved =
          previewStatus?.state == LessonMediaPreviewState.failed &&
          previewStatus?.failureKind ==
              LessonMediaPreviewFailureKind.unresolved;
      if (shouldLogUnresolved) {
        logUnresolvedLessonMediaRender(
          event: 'UNRESOLVED_LESSON_MEDIA_RENDER',
          surface: 'studio_media_list_preview',
          mediaType: kind,
          lessonMediaId: lessonMediaId,
        );
      }
      if (mounted && context.mounted) {
        showSnack(context, 'Förhandsvisning kunde inte laddas.');
      }
    }
  }

  Future<void> _handleMediaReorder(int oldIndex, int newIndex) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final lessonId = _selectedLessonId;
    if (lessonId == null) return;
    setState(() {
      if (newIndex > oldIndex) newIndex -= 1;
      final item = _lessonMedia.removeAt(oldIndex);
      _lessonMedia.insert(newIndex, item);
    });
    try {
      final mediaIds = _lessonMedia
          .map((media) => media.lessonMediaId)
          .toList();
      if (mediaIds.length != _lessonMedia.length) {
        throw StateError('Ett eller flera media saknar id.');
      }
      await _studioRepo.reorderLessonMedia(lessonId, mediaIds);
    } catch (e, stackTrace) {
      if (!mounted) return;
      _showFriendlyErrorSnack('Kunde inte spara ordning', e, stackTrace);
      await _loadLessonMedia();
    }
  }

  Future<void> _updateLessonMediaDisplayOrientation(
    StudioLessonMediaItem media,
    LessonVideoDisplayOrientation displayOrientation,
  ) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (media.mediaType.trim().toLowerCase() != 'video') {
      return;
    }
    final lessonMediaId = media.lessonMediaId.trim();
    if (lessonMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Video saknar ID och kan inte uppdateras.');
      }
      return;
    }
    final currentOrientation =
        media.displayOrientation ?? LessonVideoDisplayOrientation.landscape;
    if (currentOrientation == displayOrientation ||
        _lessonMediaOrientationUpdating.contains(lessonMediaId)) {
      return;
    }
    final hadExplicitOrientation = media.displayOrientation != null;
    setState(() {
      _lessonMediaOrientationUpdating.add(lessonMediaId);
      _lessonMedia = [
        for (final item in _lessonMedia)
          if (item.lessonMediaId == lessonMediaId)
            item.copyWith(displayOrientation: displayOrientation)
          else
            item,
      ];
    });
    try {
      final updated = await _studioRepo.updateLessonMediaDisplayOrientation(
        lessonMediaId: lessonMediaId,
        displayOrientation: displayOrientation,
      );
      if (!mounted) return;
      setState(() {
        _lessonMedia = [
          for (final item in _lessonMedia)
            if (item.lessonMediaId == lessonMediaId)
              item.copyWith(
                lessonId: updated.lessonId,
                position: updated.position,
                mediaType: updated.mediaType,
                state: updated.state,
                mediaAssetId: updated.mediaAssetId,
                displayOrientation: updated.displayOrientation,
              )
            else
              item,
        ];
      });
    } catch (e, stackTrace) {
      if (mounted) {
        setState(() {
          _lessonMedia = [
            for (final item in _lessonMedia)
              if (item.lessonMediaId == lessonMediaId)
                item.copyWith(
                  displayOrientation: currentOrientation,
                  clearDisplayOrientation: !hadExplicitOrientation,
                )
              else
                item,
          ];
        });
      }
      _showFriendlyErrorSnack(
        'Kunde inte uppdatera videoformat',
        e,
        stackTrace,
      );
    } finally {
      if (mounted) {
        setState(() {
          _lessonMediaOrientationUpdating.remove(lessonMediaId);
        });
      }
    }
  }

  Future<void> _deleteMedia(StudioLessonMediaItem media) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final lessonId = _selectedLessonId;
    if (lessonId == null) return;
    final lessonMediaId = media.lessonMediaId.trim();
    if (lessonMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media saknar ID och kan inte tas bort.');
      }
      return;
    }
    StudioLessonMediaItem? authoritativeMedia;
    try {
      authoritativeMedia = await _readAuthoritativeLessonMediaForDelete(
        lessonId: lessonId,
        lessonMediaId: lessonMediaId,
      );
    } catch (e, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte kontrollera media', e, stackTrace);
      return;
    }
    if (authoritativeMedia == null) {
      ref.read(lessonMediaPreviewCacheProvider).invalidate([lessonMediaId]);
      if (mounted && _selectedLessonId == lessonId) {
        _removeLessonMediaCardLocally(lessonMediaId);
        await _loadLessonMedia(lessonId: lessonId);
      }
      if (mounted && context.mounted) {
        showSnack(context, 'Media finns inte längre.');
      }
      return;
    }
    if (_lessonAlreadyContainsMediaId(lessonMediaId)) {
      _showLessonMediaContentReferenceSnack(persisted: false);
      return;
    }
    var mediaState = authoritativeMedia.assetState;
    if (mediaState == 'processing') {
      if (mounted && context.mounted) {
        showSnack(context, 'Bearbetas fortfarande');
      }
      return;
    }
    final deleteAll = mediaState == 'ready';
    if (!deleteAll &&
        mediaState != 'pending_upload' &&
        mediaState != 'uploaded' &&
        mediaState != 'failed') {
      if (mounted && context.mounted) {
        showSnack(context, 'Media kan inte tas bort från sitt nuvarande läge.');
      }
      return;
    }
    if (!mounted || !context.mounted) return;
    final confirm = await _confirmLessonMediaDelete(deleteAll: deleteAll);
    if (confirm != true) return;
    try {
      if (deleteAll) {
        final preparedForDeleteAll = await _preparePermanentLessonMediaDelete(
          lessonId: lessonId,
          lessonMediaId: lessonMediaId,
        );
        if (!preparedForDeleteAll) return;
        authoritativeMedia = await _readAuthoritativeLessonMediaForDelete(
          lessonId: lessonId,
          lessonMediaId: lessonMediaId,
        );
        if (authoritativeMedia == null) {
          ref.read(lessonMediaPreviewCacheProvider).invalidate([lessonMediaId]);
          if (mounted && _selectedLessonId == lessonId) {
            _removeLessonMediaCardLocally(lessonMediaId);
            await _loadLessonMedia(lessonId: lessonId);
          }
          if (mounted && context.mounted) {
            showSnack(context, 'Media finns inte längre.');
          }
          return;
        }
        mediaState = authoritativeMedia.assetState;
        if (mediaState == 'processing') {
          if (mounted && context.mounted) {
            showSnack(context, 'Bearbetas fortfarande');
          }
          return;
        }
        if (mediaState != 'ready') {
          if (mounted && context.mounted) {
            showSnack(
              context,
              'Media kan inte tas bort från sitt nuvarande läge.',
            );
          }
          return;
        }
      }
      ref.read(lessonMediaPreviewCacheProvider).invalidate([lessonMediaId]);
      await _studioRepo.deleteLessonMedia(
        lessonId,
        lessonMediaId,
        deleteAll: deleteAll,
      );
      if (mounted && _selectedLessonId == lessonId) {
        _removeLessonMediaCardLocally(lessonMediaId);
        await _loadLessonMedia(lessonId: lessonId);
      }
      if (mounted && context.mounted) {
        showSnack(
          context,
          deleteAll
              ? 'Media raderad permanent.'
              : 'Media togs bort från listan.',
        );
      }
    } on DioException catch (e, stackTrace) {
      if (e.response?.statusCode == 404) {
        if (mounted && _selectedLessonId == lessonId) {
          _removeLessonMediaCardLocally(lessonMediaId);
          await _loadLessonMedia(lessonId: lessonId);
        }
        if (mounted && context.mounted) {
          showSnack(context, 'Media finns inte längre.');
        }
        return;
      }
      if (_isLessonMediaContentReferenceConflict(e)) {
        _showLessonMediaContentReferenceSnack(persisted: true);
        return;
      }
      _showFriendlyErrorSnack('Kunde inte radera media', e, stackTrace);
    } catch (e, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte radera media', e, stackTrace);
    }
  }

  Future<bool> _preparePermanentLessonMediaDelete({
    required String lessonId,
    required String lessonMediaId,
  }) async {
    if (_lessonAlreadyContainsMediaId(lessonMediaId)) {
      _showLessonMediaContentReferenceSnack(persisted: false);
      return false;
    }
    if (_lessonContentDirty) {
      final saved = await _saveLessonContent(showSuccessSnack: false);
      if (!saved) return false;
    }
    if (!mounted || _selectedLessonId != lessonId) {
      return false;
    }
    if (_lessonAlreadyContainsMediaId(lessonMediaId)) {
      _showLessonMediaContentReferenceSnack(persisted: false);
      return false;
    }

    final persistedContent = await _studioRepo.readLessonContent(lessonId);
    if (!mounted || _selectedLessonId != lessonId) {
      return false;
    }
    final persistedMediaIds = _embeddedLessonMediaIdsFromDocument(
      persistedContent.contentDocument,
    );
    if (persistedMediaIds.contains(lessonMediaId)) {
      _showLessonMediaContentReferenceSnack(persisted: true);
      return false;
    }
    return true;
  }

  bool _isLessonMediaContentReferenceConflict(DioException error) {
    if (error.response?.statusCode != 409) {
      return false;
    }
    final data = error.response?.data;
    if (data is String) {
      return data.trim() == _lessonMediaContentReferenceConflictDetail;
    }
    if (data is Map) {
      final detail = data['detail'];
      return detail is String &&
          detail.trim() == _lessonMediaContentReferenceConflictDetail;
    }
    return false;
  }

  void _showLessonMediaContentReferenceSnack({required bool persisted}) {
    if (!mounted || !context.mounted) return;
    showSnack(
      context,
      persisted
          ? _lessonMediaPersistedContentReferenceMessage
          : _lessonMediaCurrentContentReferenceMessage,
    );
  }

  Future<StudioLessonMediaItem?> _readAuthoritativeLessonMediaForDelete({
    required String lessonId,
    required String lessonMediaId,
  }) async {
    try {
      final placements = await _readCanonicalLessonMedia(lessonId);
      if (!mounted || _selectedLessonId != lessonId) {
        return null;
      }
      final previousMedia = List<StudioLessonMediaItem>.from(_lessonMedia);
      _syncLessonMediaPreviewCache(
        previousMedia: previousMedia,
        nextMedia: placements,
      );
      setState(() {
        _lessonMedia = placements;
        _lessonMediaLessonId = lessonId;
        _mediaLoadError = null;
      });
      for (final placement in placements) {
        if (placement.lessonMediaId == lessonMediaId &&
            placement.lessonId == lessonId) {
          return placement;
        }
      }
      return null;
    } on DioException catch (error) {
      if (error.response?.statusCode == 404) {
        return null;
      }
      rethrow;
    }
  }

  Future<bool?> _confirmLessonMediaDelete({required bool deleteAll}) {
    if (!mounted || !context.mounted) {
      return Future<bool?>.value(false);
    }
    return showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(
          deleteAll ? 'Radera media permanent?' : 'Ta bort media från listan?',
        ),
        content: Text(
          deleteAll
              ? 'Det här tar bort media från lektionslistan och raderar själva '
                    'mediafilen, uppspelningsfiler och lagringsobjekt permanent. '
                    'Åtgärden kan inte ångras.'
              : 'Det här tar bara bort placeringen från lektionslistan. '
                    'Själva mediafilen och lagringen raderas inte.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          TextButton.icon(
            style: deleteAll
                ? TextButton.styleFrom(
                    foregroundColor: Theme.of(dialogContext).colorScheme.error,
                  )
                : null,
            onPressed: () => Navigator.of(dialogContext).pop(true),
            icon: Icon(
              deleteAll ? Icons.delete_forever_outlined : Icons.delete_outline,
            ),
            label: Text(deleteAll ? 'Radera permanent' : 'Ta bort från listan'),
          ),
        ],
      ),
    );
  }

  void _removeLessonMediaCardLocally(String lessonMediaId) {
    if (!mounted) return;
    setState(() {
      final remaining = _lessonMedia
          .where((item) => item.lessonMediaId != lessonMediaId)
          .toList(growable: false);
      _lessonMedia = [
        for (var index = 0; index < remaining.length; index += 1)
          remaining[index].copyWith(position: index + 1),
      ];
    });
  }

  Future<void> _handleExerciseMediaReorder(int oldIndex, int newIndex) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final exerciseId = _selectedExerciseId;
    if (exerciseId == null) return;
    setState(() {
      if (newIndex > oldIndex) newIndex -= 1;
      final item = _exerciseMedia.removeAt(oldIndex);
      _exerciseMedia.insert(newIndex, item);
      _exerciseMedia = [
        for (var index = 0; index < _exerciseMedia.length; index += 1)
          _exerciseMedia[index].copyWith(position: index + 1),
      ];
    });
    try {
      final mediaIds = _exerciseMedia
          .map((media) => media.exerciseMediaId)
          .toList(growable: false);
      if (mediaIds.length != _exerciseMedia.length) {
        throw StateError('Ett eller flera övningsmedia saknar id.');
      }
      final reordered = await _studioRepo.reorderExerciseMedia(
        exerciseId,
        mediaIds,
      );
      if (!mounted || exerciseId != _selectedExerciseId) return;
      setState(() {
        _exerciseMedia = reordered;
        _exerciseMediaExerciseId = exerciseId;
      });
    } catch (e, stackTrace) {
      if (!mounted) return;
      _showFriendlyErrorSnack(
        'Kunde inte spara övningsmediaordning',
        e,
        stackTrace,
      );
      await _loadExerciseMedia(exerciseId: exerciseId);
    }
  }

  Future<void> _deleteExerciseMedia(StudioExerciseMediaItem media) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final exerciseId = _selectedExerciseId;
    if (exerciseId == null) return;
    final exerciseMediaId = media.exerciseMediaId.trim();
    if (exerciseMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media saknar ID och kan inte tas bort.');
      }
      return;
    }
    if (_exerciseAlreadyContainsMediaId(exerciseMediaId)) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media används i övningen.');
      }
      return;
    }
    try {
      await _studioRepo.deleteExerciseMedia(exerciseMediaId);
      if (!mounted || exerciseId != _selectedExerciseId) return;
      setState(() {
        final remaining = _exerciseMedia
            .where((item) => item.exerciseMediaId != exerciseMediaId)
            .toList(growable: false);
        _exerciseMedia = [
          for (var index = 0; index < remaining.length; index += 1)
            remaining[index].copyWith(position: index + 1),
        ];
      });
      if (mounted && context.mounted) {
        showSnack(context, 'Övningsmedia borttaget.');
      }
    } catch (e, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte ta bort övningsmedia', e, stackTrace);
    }
  }

  Widget _buildExerciseMediaList(BuildContext context) {
    if (_exerciseMedia.isEmpty) {
      return const Text('Inget övningsmedia uppladdat ännu.');
    }
    return SizedBox(
      height: 260,
      child: ReorderableListView.builder(
        itemCount: _exerciseMedia.length,
        onReorder: _handleExerciseMediaReorder,
        buildDefaultDragHandles: false,
        padding: const EdgeInsets.symmetric(vertical: 4),
        itemBuilder: (context, index) {
          final media = _exerciseMedia[index];
          final theme = Theme.of(context);
          final kind = media.mediaType;
          final statusKey = media.assetState == 'ready'
              ? 'ready'
              : media.assetState == 'failed'
              ? 'failed'
              : 'processing';
          final statusColor = statusKey == 'ready'
              ? theme.colorScheme.primary
              : statusKey == 'failed'
              ? theme.colorScheme.error
              : theme.colorScheme.secondary;
          final canInsert =
              !_lessonPreviewMode &&
              !_exerciseAlreadyContainsMediaId(media.exerciseMediaId);
          final fileName = media.originalName?.trim().isNotEmpty == true
              ? media.originalName!.trim()
              : 'exercise_media_${media.exerciseMediaId}';

          return Padding(
            key: ValueKey(media.exerciseMediaId),
            padding: const EdgeInsets.only(bottom: 8),
            child: GlassCard(
              padding: EdgeInsets.zero,
              borderRadius: BorderRadius.circular(16),
              opacity: 0.16,
              borderColor: Colors.white.withValues(alpha: 0.28),
              child: ListTile(
                onTap: canInsert ? () => _insertMediaIntoExercise(media) : null,
                leading: CircleAvatar(
                  radius: 24,
                  backgroundColor: theme.colorScheme.surfaceContainerHighest,
                  foregroundColor: theme.colorScheme.onSurfaceVariant,
                  child: Icon(_iconForMedia(kind)),
                ),
                title: Text(
                  fileName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Chip(
                          label: Text(_mediaStatusLabel(statusKey)),
                          visualDensity: VisualDensity.compact,
                          backgroundColor: statusColor.withValues(alpha: 0.14),
                          side: BorderSide(
                            color: statusColor.withValues(alpha: 0.35),
                          ),
                          labelStyle: theme.textTheme.labelSmall?.copyWith(
                            color: statusColor,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                    Text('Övningsmedia', style: theme.textTheme.labelSmall),
                    Text(
                      'Position ${media.position} - ${kind.toUpperCase()}',
                      style: theme.textTheme.labelSmall,
                    ),
                    Text(
                      _pipelineLabel(media.state),
                      style: theme.textTheme.labelSmall,
                    ),
                    if (kind == 'video')
                      Text(
                        'Video/HLS visas när backendens övningsuppspelning är klar.',
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                  ],
                ),
                trailing: TooltipVisibility(
                  visible: false,
                  child: Wrap(
                    spacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      IconButton(
                        tooltip: 'Infoga i övningen',
                        icon: Icon(_iconForMedia(kind)),
                        onPressed: canInsert
                            ? () => _insertMediaIntoExercise(media)
                            : null,
                      ),
                      IconButton(
                        tooltip: 'Ta bort',
                        icon: const Icon(Icons.delete_outline),
                        onPressed: _lessonPreviewMode
                            ? null
                            : () => _deleteExerciseMedia(media),
                      ),
                      if (!_lessonPreviewMode)
                        ReorderableDragStartListener(
                          index: index,
                          child: const Icon(Icons.drag_handle_rounded),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  bool _replaceLessonMediaReferencesInEditor({
    required String fromLessonMediaId,
    required StudioLessonMediaItem replacementMedia,
  }) {
    if (!_requireEditModeForMutation()) {
      return false;
    }
    final fromId = fromLessonMediaId;
    final toId = replacementMedia.lessonMediaId;
    if (fromId.isEmpty || toId.isEmpty) return false;

    final contentChanged = _lessonEditorController.replaceMediaReference(
      fromLessonMediaId: fromId,
      toLessonMediaId: toId,
      mediaType: replacementMedia.mediaType,
    );
    if (!contentChanged) return false;
    _resetLessonPreviewHydrationValues(bumpRevision: true);
    return true;
  }

  Future<void> _replaceAudioMedia(
    StudioLessonMediaItem media,
    int index,
  ) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final lessonId = _selectedLessonId;
    final courseId = _lessonCourseId(lessonId);
    if (lessonId == null || courseId == null || courseId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Spara lektionen för att kunna byta ljud.');
      }
      return;
    }

    final oldLessonMediaId = media.lessonMediaId;
    if (oldLessonMediaId.isEmpty) {
      if (mounted && context.mounted) {
        showSnack(context, 'Media saknar ID och kan inte bytas ut.');
      }
      return;
    }

    final fileName = _fileNameFromMedia(media);
    var token = _captureEditorToken();

    final newLessonMediaId = await showDialog<String?>(
      context: context,
      builder: (context) => WavReplaceDialog(
        courseId: courseId,
        lessonId: lessonId,
        existingFileName: fileName,
        replacementLessonMediaId: oldLessonMediaId,
        onMediaUpdated: _loadLessonMedia,
      ),
    );
    if (!mounted || !_isEditorTokenValid(token)) return;
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (newLessonMediaId == null || newLessonMediaId.isEmpty) return;

    setState(() => _mediaStatus = 'Ersätter ljud…');

    try {
      await _loadLessonMedia();
      if (!mounted || !_isEditorTokenValid(token)) return;
      if (!_requireEditModeForMutation()) {
        return;
      }

      StudioLessonMediaItem? newMedia;
      for (final item in _lessonMedia) {
        if (item.lessonMediaId == newLessonMediaId) {
          newMedia = item;
          break;
        }
      }

      if (newMedia == null) {
        if (mounted && context.mounted) {
          showSnack(context, 'Kunde inte hitta den nya ljudfilen.');
        }
        setState(() => _mediaStatus = null);
        return;
      }

      if (newMedia.lessonMediaId == oldLessonMediaId) {
        await _loadLessonMedia();
        if (!mounted || !_isEditorTokenValid(token)) return;
        if (mounted && context.mounted) {
          showSnack(context, 'Ljud ersatt.');
        }
        if (mounted) {
          setState(() => _mediaStatus = 'Ljud ersatt.');
        }
        return;
      }

      final contentChanged = _replaceLessonMediaReferencesInEditor(
        fromLessonMediaId: oldLessonMediaId,
        replacementMedia: newMedia,
      );
      if (contentChanged) {
        token = _captureEditorToken();
        final saved = await _saveLessonContent(showSuccessSnack: false);
        if (!saved) {
          if (mounted && context.mounted) {
            showSnack(
              context,
              'Kunde inte spara lektionen – den gamla ljudfilen är kvar.',
            );
          }
          setState(() => _mediaStatus = null);
          return;
        }
        if (!_isEditorTokenValid(token)) return;
      }

      final ids = _lessonMedia.map((item) => item.lessonMediaId).toList();
      final oldIndex = ids.indexOf(oldLessonMediaId);
      final newIndex = ids.indexOf(newLessonMediaId);
      if (newIndex < 0) {
        if (mounted && context.mounted) {
          showSnack(context, 'Kunde inte hitta den nya ljudfilen i listan.');
        }
        setState(() => _mediaStatus = null);
        return;
      }

      var insertIndex = oldIndex >= 0 ? oldIndex : index;
      insertIndex = insertIndex.clamp(0, ids.length - 1);

      final reordered = [...ids];
      reordered.removeAt(newIndex);
      final adjustedInsertIndex = newIndex < insertIndex
          ? max(0, insertIndex - 1)
          : insertIndex;
      reordered.insert(
        adjustedInsertIndex.clamp(0, reordered.length),
        newLessonMediaId,
      );

      await _studioRepo.reorderLessonMedia(lessonId, reordered);
      if (!_isEditorTokenValid(token)) return;
      await _studioRepo.deleteLessonMedia(lessonId, oldLessonMediaId);
      if (!_isEditorTokenValid(token)) return;
      await _loadLessonMedia();
      if (!mounted || !_isEditorTokenValid(token)) return;

      if (mounted && context.mounted) {
        showSnack(context, 'Ljud ersatt.');
      }
      if (mounted) {
        setState(() => _mediaStatus = 'Ljud ersatt.');
      }
    } catch (e, stackTrace) {
      if (mounted) {
        setState(() => _mediaStatus = null);
      }
      _showFriendlyErrorSnack('Kunde inte byta ljud', e, stackTrace);
    }
  }

  int? _parseCoursePriceOre() {
    final text = _coursePriceCtrl.text.trim();
    if (text.isEmpty) return null;
    return parseSekInputToOre(text);
  }

  int? _parseCourseDripIntervalDays() {
    return _parsePositiveIntText(_courseDripIntervalCtrl.text);
  }

  void _setTextControllerValue(
    TextEditingController controller,
    String nextText,
  ) {
    if (controller.text == nextText) {
      return;
    }
    controller.value = TextEditingValue(
      text: nextText,
      selection: TextSelection.collapsed(offset: nextText.length),
    );
  }

  TextEditingController _createCourseCustomScheduleController(String text) {
    final controller = TextEditingController(text: text);
    controller.addListener(_handleCustomScheduleControllerUpdated);
    return controller;
  }

  void _disposeCourseCustomScheduleController(
    TextEditingController controller,
  ) {
    controller.removeListener(_handleCustomScheduleControllerUpdated);
    controller.dispose();
  }

  void _handleCustomScheduleControllerUpdated() {
    if (!mounted) {
      return;
    }
    setState(() {});
  }

  void _hydrateCourseCustomScheduleControllers(Map<String, int> seededValues) {
    final validLessonIds = _lessons.isEmpty
        ? seededValues.keys.toSet()
        : <String>{for (final lesson in _lessons) lesson.id};
    for (final lessonId in _courseCustomScheduleCtrls.keys.toList()) {
      if (!validLessonIds.contains(lessonId)) {
        final removed = _courseCustomScheduleCtrls.remove(lessonId);
        if (removed != null) {
          _disposeCourseCustomScheduleController(removed);
        }
      }
    }

    if (_lessons.isEmpty) {
      for (final entry in seededValues.entries) {
        final controller = _courseCustomScheduleCtrls[entry.key];
        final nextText = '${entry.value}';
        if (controller == null) {
          _courseCustomScheduleCtrls[entry.key] =
              _createCourseCustomScheduleController(nextText);
        } else {
          _setTextControllerValue(controller, nextText);
        }
      }
      return;
    }

    var previousOffsetDays = 0;
    for (var index = 0; index < _lessons.length; index += 1) {
      final lesson = _lessons[index];
      final nextValue =
          seededValues[lesson.id] ?? (index == 0 ? 0 : previousOffsetDays);
      final nextText = '$nextValue';
      final controller = _courseCustomScheduleCtrls[lesson.id];
      if (controller == null) {
        _courseCustomScheduleCtrls[lesson.id] =
            _createCourseCustomScheduleController(nextText);
      } else {
        _setTextControllerValue(controller, nextText);
      }
      previousOffsetDays = nextValue;
    }
  }

  void _ensureCourseCustomScheduleControllers() {
    if (_lessons.isEmpty) {
      return;
    }
    final validLessonIds = <String>{for (final lesson in _lessons) lesson.id};
    for (final lessonId in _courseCustomScheduleCtrls.keys.toList()) {
      if (!validLessonIds.contains(lessonId)) {
        final removed = _courseCustomScheduleCtrls.remove(lessonId);
        if (removed != null) {
          _disposeCourseCustomScheduleController(removed);
        }
      }
    }

    var previousOffsetDays = 0;
    for (var index = 0; index < _lessons.length; index += 1) {
      final lesson = _lessons[index];
      final controller = _courseCustomScheduleCtrls[lesson.id];
      if (controller == null) {
        _courseCustomScheduleCtrls[lesson.id] =
            _createCourseCustomScheduleController(
              '${index == 0 ? 0 : previousOffsetDays}',
            );
        continue;
      }
      final parsedValue = _parsePositiveIntText(controller.text);
      previousOffsetDays = parsedValue ?? (index == 0 ? 0 : previousOffsetDays);
    }
  }

  TextEditingController _customScheduleControllerForLesson(
    LessonStudio lesson,
    int index,
  ) {
    final existing = _courseCustomScheduleCtrls[lesson.id];
    if (existing != null) {
      return existing;
    }
    final previousOffsetDays = index <= 0
        ? 0
        : (_parsePositiveIntText(
                _courseCustomScheduleCtrls[_lessons[index - 1].id]?.text ?? '',
              ) ??
              0);
    final controller = _createCourseCustomScheduleController(
      '${index == 0 ? 0 : previousOffsetDays}',
    );
    _courseCustomScheduleCtrls[lesson.id] = controller;
    return controller;
  }

  List<_CustomScheduleTimelineRowState>
  _buildCustomScheduleTimelineRowStates() {
    if (_lessons.isEmpty) {
      return const <_CustomScheduleTimelineRowState>[];
    }

    final rows = <_CustomScheduleTimelineRowState>[];
    for (var index = 0; index < _lessons.length; index += 1) {
      final lesson = _lessons[index];
      final controller = _customScheduleControllerForLesson(lesson, index);
      final rawValue = controller.text.trim();
      final unlockOffsetDays = int.tryParse(rawValue);
      final previousUnlockOffsetDays = index <= 0
          ? null
          : int.tryParse(
              _customScheduleControllerForLesson(
                _lessons[index - 1],
                index - 1,
              ).text.trim(),
            );
      _CustomScheduleRowValidationKind? validationKind;
      if (rawValue.isEmpty) {
        validationKind = _CustomScheduleRowValidationKind.missingValue;
      } else if (unlockOffsetDays == null) {
        validationKind = _CustomScheduleRowValidationKind.invalidInteger;
      } else if (unlockOffsetDays < 0) {
        validationKind = _CustomScheduleRowValidationKind.negativeValue;
      } else if (index == 0 &&
          unlockOffsetDays != 0 &&
          !_courseScheduleLocked) {
        validationKind = _CustomScheduleRowValidationKind.firstLessonMustBeZero;
      } else if (previousUnlockOffsetDays != null &&
          previousUnlockOffsetDays >= 0 &&
          unlockOffsetDays < previousUnlockOffsetDays) {
        validationKind = _CustomScheduleRowValidationKind.decreasingOffset;
      }

      rows.add(
        _CustomScheduleTimelineRowState(
          lesson: lesson,
          index: index,
          rawValue: rawValue,
          unlockOffsetDays: unlockOffsetDays,
          previousUnlockOffsetDays: previousUnlockOffsetDays,
          validationKind: validationKind,
        ),
      );
    }
    return rows;
  }

  _CustomScheduleSummaryState _buildCustomScheduleSummaryState(
    List<_CustomScheduleTimelineRowState> rows,
  ) {
    final firstOffsetDays = rows.isEmpty ? null : rows.first.unlockOffsetDays;
    final lastOffsetDays = rows.isEmpty ? null : rows.last.unlockOffsetDays;
    final startLabel = firstOffsetDays == null
        ? 'dag -'
        : 'dag $firstOffsetDays';
    final lastLessonLabel = lastOffsetDays == null
        ? 'dag -'
        : 'dag $lastOffsetDays';
    return _CustomScheduleSummaryState(
      lessonCount: rows.length,
      startLabel: startLabel,
      lastLessonLabel: lastLessonLabel,
    );
  }

  String? _customTimelineTransitionExplanationText() {
    if (_courseDripMode != DripAuthoringMode.customLessonOffsets) {
      return null;
    }
    switch (_courseCustomTimelineEntrySourceMode) {
      case DripAuthoringMode.legacyUniformDrip:
        return 'Anpassat schema ers\u00E4tter fast intervall f\u00F6r kursen.';
      case DripAuthoringMode.noDripImmediateAccess:
        return 'Du anger nu n\u00E4r varje lektion blir tillg\u00E4nglig i kursens ordning.';
      case DripAuthoringMode.customLessonOffsets:
      case null:
        return null;
    }
  }

  String _lessonCountLabel(int lessonCount) {
    if (lessonCount == 1) {
      return '1 lektion';
    }
    return '$lessonCount lektioner';
  }

  List<Map<String, Object?>>? _buildCustomScheduleRowsPayload() {
    if (_lessonsLoading) {
      showSnack(context, 'Lektionerna laddas fortfarande.');
      return null;
    }
    final rowStates = _buildCustomScheduleTimelineRowStates();
    for (final rowState in rowStates) {
      switch (rowState.validationKind) {
        case _CustomScheduleRowValidationKind.missingValue:
          showSnack(
            context,
            'Alla lektioner måste ha ett antal dagar innan upplåsning.',
          );
          return null;
        case _CustomScheduleRowValidationKind.invalidInteger:
        case _CustomScheduleRowValidationKind.negativeValue:
          showSnack(
            context,
            'Varje lektion måste ha ett heltal större än eller lika med 0.',
          );
          return null;
        case _CustomScheduleRowValidationKind.firstLessonMustBeZero:
          showSnack(context, 'Första lektionen måste ha värdet 0.');
          return null;
        case _CustomScheduleRowValidationKind.decreasingOffset:
          showSnack(
            context,
            'Anpassat schema måste vara icke-minskande i lektionsordning.',
          );
          return null;
        case null:
          break;
      }
    }
    final rows = <Map<String, Object?>>[];
    for (final rowState in rowStates) {
      final unlockOffsetDays = rowState.unlockOffsetDays;
      if (unlockOffsetDays == null) {
        return null;
      }
      rows.add(<String, Object?>{
        'lesson_id': rowState.lesson.id,
        'unlock_offset_days': unlockOffsetDays,
      });
    }
    return rows;
  }

  Map<String, Object?>? _buildCourseDripAuthoringPayload() {
    switch (_courseDripMode) {
      case DripAuthoringMode.noDripImmediateAccess:
        return <String, Object?>{'mode': _courseDripMode.apiValue};
      case DripAuthoringMode.legacyUniformDrip:
        final intervalDays = _parseCourseDripIntervalDays();
        if (intervalDays == null || intervalDays <= 0) {
          showSnack(context, 'Antal dagar måste vara ett heltal större än 0.');
          return null;
        }
        return <String, Object?>{
          'mode': _courseDripMode.apiValue,
          'legacy_uniform': <String, Object?>{
            'drip_interval_days': intervalDays,
          },
        };
      case DripAuthoringMode.customLessonOffsets:
        final rows = _buildCustomScheduleRowsPayload();
        if (rows == null) {
          return null;
        }
        return <String, Object?>{
          'mode': _courseDripMode.apiValue,
          'custom_schedule': <String, Object?>{'rows': rows},
        };
    }
  }

  bool _isCourseScheduleLockedError(Object error) {
    if (error is! DioException) {
      return false;
    }
    final data = error.response?.data;
    if (data is Map) {
      if (data['code'] == 'studio_course_schedule_locked') {
        return true;
      }
      if (data['schedule_locked'] == true) {
        return true;
      }
      final detail = data['detail'];
      if (detail is String &&
          detail.toLowerCase().contains(
            'schedule-affecting edits are locked',
          )) {
        return true;
      }
    }
    return error.response?.statusCode == 409;
  }

  String _defaultDraftCourseSlug() {
    final suffix = _uuid.v4().replaceAll('-', '').substring(0, 8);
    return 'ny-kurs-$suffix';
  }

  void _invalidateCourseReadProviders() {
    ref.invalidate(myCoursesProvider);
    ref.invalidate(studioCoursesProvider);
    ref.invalidate(landing.popularCoursesProvider);
    ref.invalidate(coursesProvider);
  }

  void _markTeacherCourseFamilyOperationalIndexStale(
    TeacherCourseFamilyOperationalIndexFreshnessCause cause,
  ) {
    ref
        .read(teacherCourseFamilyOperationalIndexFreshnessProvider)
        .markStale(cause);
  }

  void _invalidatePublishedCourseReadProviders() {
    _invalidateCourseReadProviders();
    ref.invalidate(landing.introShowcaseCoursesProvider);
    ref.invalidate(landing.introCoursesProvider);
    ref.invalidate(homeEntryViewProvider);
    ref.invalidate(homeAudioProvider);
  }

  Future<_CourseCreateInput?> _showCourseCreateDialog() async {
    return showDialog<_CourseCreateInput>(
      context: context,
      builder: (_) => _CourseCreateDialog(
        defaultSlug: _defaultDraftCourseSlug(),
        courseFamilies: _courseFamilies,
        initialCourseGroupId: _currentCourseFamily()?.id,
      ),
    );
  }

  Future<String?> _showCourseFamilyCreateDialog() async {
    return showDialog<String>(
      context: context,
      builder: (_) => const _CourseFamilyCreateDialog(),
    );
  }

  Future<String?> _showCourseFamilyRenameDialog(String initialName) async {
    return showDialog<String>(
      context: context,
      builder: (_) => _CourseFamilyRenameDialog(initialName: initialName),
    );
  }

  Future<void> _refreshCourseFamiliesOnly() async {
    final refreshedFamilies = await _studioRepo.myCourseFamilies();
    if (!mounted) {
      return;
    }
    setState(() {
      _courseFamilies = refreshedFamilies;
      _managedCourseFamilyId = _courseFamilyManagementTarget(
        selectedCourseId: _selectedCourseId,
        currentValue: _managedCourseFamilyId,
        courseFamilies: refreshedFamilies,
      );
    });
  }

  Future<CourseStudio?> _refreshSelectedCourseAuthoringState({
    required String selectedCourseId,
    bool reloadLessons = false,
    String? preferredManagedCourseFamilyId,
  }) async {
    final results = await Future.wait<Object>([
      _studioRepo.myCourses(),
      _studioRepo.myCourseFamilies(),
    ]);
    final refreshedCourses = List<CourseStudio>.from(
      results[0] as List<CourseStudio>,
    );
    final refreshedFamilies = List<CourseFamilyStudio>.from(
      results[1] as List<CourseFamilyStudio>,
    );
    final canonicalCourse = _courseById(selectedCourseId, refreshedCourses);
    if (!mounted) {
      return canonicalCourse;
    }
    final effectiveSelectedCourseId =
        canonicalCourse?.id ?? _firstCourseId(refreshedCourses);
    final nextCourses = canonicalCourse == null
        ? refreshedCourses
        : _adoptCourseById(refreshedCourses, canonicalCourse);
    setState(() {
      _courses = nextCourses;
      _courseFamilies = refreshedFamilies;
      _selectedCourseId = effectiveSelectedCourseId;
      _managedCourseFamilyId = _courseFamilyManagementTarget(
        selectedCourseId: effectiveSelectedCourseId,
        currentValue: preferredManagedCourseFamilyId ?? _managedCourseFamilyId,
        courses: nextCourses,
        courseFamilies: refreshedFamilies,
      );
    });
    _invalidateCourseReadProviders();
    if (effectiveSelectedCourseId != null) {
      await _loadCourseMeta();
      if (reloadLessons) {
        await _loadLessons(preserveSelection: false);
      }
    }
    return canonicalCourse;
  }

  Future<void> _reorderSelectedCourseWithinFamily(int newPosition) async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final course = _courseById(_selectedCourseId);
    final family = _selectedCourseFamilySummary();
    if (course == null || family == null || _updatingCourseFamily) {
      return;
    }
    if (newPosition < 0 || newPosition >= family.courses.length) {
      return;
    }

    setState(() => _updatingCourseFamily = true);
    try {
      final updated = await _studioRepo.reorderCourseWithinFamily(
        course.id,
        groupPosition: newPosition,
      );
      await _refreshSelectedCourseAuthoringState(selectedCourseId: updated.id);
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Kursordningen uppdaterad.');
    } catch (error, stackTrace) {
      _showFriendlyErrorSnack(
        'Kunde inte uppdatera kursordningen',
        error,
        stackTrace,
      );
    } finally {
      if (mounted) {
        setState(() => _updatingCourseFamily = false);
      }
    }
  }

  Future<void> _promptCreateCourse() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_creatingCourse) return;
    if (_courseFamilies.isEmpty) {
      showSnack(context, 'Skapa en kursfamilj först.');
      return;
    }
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;

    final input = await _showCourseCreateDialog();
    if (input == null || !mounted) return;

    setState(() => _creatingCourse = true);
    try {
      final created = await _studioRepo.createCourse(
        title: input.title,
        slug: input.slug,
        courseGroupId: input.courseGroupId,
        priceAmountCents: input.priceAmountCents,
        dripEnabled: input.dripEnabled,
        dripIntervalDays: input.dripIntervalDays,
        coverMediaId: null,
      );
      _markTeacherCourseFamilyOperationalIndexStale(
        TeacherCourseFamilyOperationalIndexFreshnessCause
            .courseMembershipChanged,
      );
      if (!mounted) return;
      setState(() {
        _prepareCourseBoundarySelection(
          courseId: created.id,
          managedCourseFamilyId: input.courseGroupId,
        );
      });
      await _refreshSelectedCourseAuthoringState(
        selectedCourseId: created.id,
        reloadLessons: true,
        preferredManagedCourseFamilyId: input.courseGroupId,
      );
      if (mounted && context.mounted) {
        showSnack(context, 'Kurs skapad.');
      }
    } catch (e, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte skapa kurs', e, stackTrace);
    } finally {
      if (mounted) setState(() => _creatingCourse = false);
    }
  }

  Future<void> _promptCreateCourseFamily() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_creatingCourseFamily) return;
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;

    final name = await _showCourseFamilyCreateDialog();
    if (name == null || !mounted) {
      return;
    }

    setState(() => _creatingCourseFamily = true);
    try {
      final family = await _studioRepo.createCourseFamily(name: name);
      _markTeacherCourseFamilyOperationalIndexStale(
        TeacherCourseFamilyOperationalIndexFreshnessCause.courseFamilyChanged,
      );
      await _refreshCourseFamiliesOnly();
      if (!mounted || !context.mounted) {
        return;
      }
      showSnack(context, 'Kursfamilj skapad: ${family.name}.');
    } catch (error, stackTrace) {
      _showFriendlyErrorSnack('Kunde inte skapa kursfamilj', error, stackTrace);
    } finally {
      if (mounted) {
        setState(() => _creatingCourseFamily = false);
      }
    }
  }

  Future<void> _renameManagedCourseFamily() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_updatingCourseFamily) return;
    final family = _managedCourseFamily();
    if (family == null) {
      return;
    }
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;

    final name = await _showCourseFamilyRenameDialog(family.name);
    if (name == null || !mounted) {
      return;
    }

    setState(() => _updatingCourseFamily = true);
    try {
      final renamed = await _runWithSpecialOfferDependencyConfirmation(
        ({confirmationHash}) => _studioRepo.renameCourseFamily(
          family.id,
          name: name,
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      _markTeacherCourseFamilyOperationalIndexStale(
        TeacherCourseFamilyOperationalIndexFreshnessCause.courseFamilyChanged,
      );
      await _refreshCourseFamiliesOnly();
      if (!mounted || !context.mounted) {
        return;
      }
      showSnack(context, 'Kursfamilj uppdaterad: ${renamed.name}.');
    } catch (error, stackTrace) {
      if (error is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showFriendlyErrorSnack(
        'Kunde inte byta namn på kursfamiljen',
        error,
        stackTrace,
      );
    } finally {
      if (mounted) {
        setState(() => _updatingCourseFamily = false);
      }
    }
  }

  Future<void> _deleteManagedCourseFamily() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    if (_updatingCourseFamily) return;
    final family = _managedCourseFamily();
    if (family == null || family.courseCount > 0) {
      return;
    }
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;

    final confirm = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Ta bort kursfamilj?'),
        content: Text(
          'Detta tar bort den tomma kursfamiljen "${family.name}".',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          GradientButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Ta bort'),
          ),
        ],
      ),
    );
    if (confirm != true) return;

    setState(() => _updatingCourseFamily = true);
    try {
      await _studioRepo.deleteCourseFamily(family.id);
      _markTeacherCourseFamilyOperationalIndexStale(
        TeacherCourseFamilyOperationalIndexFreshnessCause.courseFamilyChanged,
      );
      await _refreshCourseFamiliesOnly();
      if (!mounted || !context.mounted) {
        return;
      }
      showSnack(context, 'Kursfamilj borttagen.');
    } catch (error, stackTrace) {
      _showFriendlyErrorSnack(
        'Kunde inte ta bort kursfamiljen',
        error,
        stackTrace,
      );
    } finally {
      if (mounted) {
        setState(() => _updatingCourseFamily = false);
      }
    }
  }

  Future<void> _saveCourseMeta() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _savingCourseMeta) return;
    final title = _courseTitleCtrl.text.trim();
    final slug = _courseSlugCtrl.text.trim();
    final description = _courseDescriptionCtrl.text.trim();
    final rawPriceText = _coursePriceCtrl.text.trim();
    final effectivePriceOre = _parseCoursePriceOre();

    if (title.isEmpty) {
      showSnack(context, 'Titel krävs.');
      return;
    }
    if (rawPriceText.isNotEmpty &&
        (effectivePriceOre == null || effectivePriceOre < 0)) {
      showSnack(
        context,
        'Pris måste vara ett tal ≥ 0 (t.ex. 490 eller 490.00).',
      );
      return;
    }
    final patch = <String, Object?>{
      'title': title,
      'price_amount_cents': effectivePriceOre,
    };
    if (slug.isNotEmpty) {
      patch['slug'] = slug;
    }
    _logCourseMetaPatchPayload(courseId: courseId, patch: patch);

    final requestId = ++_saveCourseRequestId;
    setState(() {
      _savingCourseMeta = true;
      _savingCoursePublicContent = true;
    });
    try {
      final updated = await _runWithSpecialOfferDependencyConfirmation(
        ({confirmationHash}) => _studioRepo.updateCourse(
          courseId,
          patch,
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      final updatedPublicContent =
          await _runWithSpecialOfferDependencyConfirmation(
            ({confirmationHash}) => _studioRepo.upsertCoursePublicContent(
              courseId,
              description: description,
              specialOfferDependencyConfirmationHash: confirmationHash,
            ),
          );
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      _logCourseMetaPatchResponse(courseId: courseId, response: updated);
      setState(() {
        _courses = _courses
            .map((course) => course.id == courseId ? updated : course)
            .toList();
        _setTextControllerValue(
          _courseDescriptionCtrl,
          updatedPublicContent.description,
        );
      });
      _invalidateCourseReadProviders();
      await _loadCourseMeta();
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Kursinformation sparad.');
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (e is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showFriendlyErrorSnack('Kunde inte spara kurs', e, stackTrace);
    } finally {
      if (mounted) {
        setState(() {
          _savingCourseMeta = false;
          _savingCoursePublicContent = false;
        });
      }
    }
  }

  Future<void> _saveCoursePublicContent() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _savingCoursePublicContent) return;
    final description = _courseDescriptionCtrl.text.trim();

    final requestId = ++_saveCoursePublicContentRequestId;
    setState(() => _savingCoursePublicContent = true);
    try {
      final updated = await _runWithSpecialOfferDependencyConfirmation(
        ({confirmationHash}) => _studioRepo.upsertCoursePublicContent(
          courseId,
          description: description,
          specialOfferDependencyConfirmationHash: confirmationHash,
        ),
      );
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCoursePublicContentRequestId,
        courseId: courseId,
      )) {
        return;
      }
      setState(() {
        _setTextControllerValue(_courseDescriptionCtrl, updated.description);
      });
      _invalidateCourseReadProviders();
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Kursbeskrivning sparad.');
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCoursePublicContentRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (e is _SpecialOfferDependencyCanceled) {
        return;
      }
      _showFriendlyErrorSnack(
        'Kunde inte spara kursbeskrivning',
        e,
        stackTrace,
      );
    } finally {
      if (mounted) setState(() => _savingCoursePublicContent = false);
    }
  }

  Future<bool> _saveCourseDripAuthoring({bool reloadOnFailure = false}) async {
    if (!_requireEditModeForMutation()) {
      return false;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _savingCourseDripAuthoring) {
      return false;
    }
    if (_courseScheduleLocked) {
      showSnack(context, _courseScheduleLockedMessage);
      return false;
    }

    final payload = _buildCourseDripAuthoringPayload();
    if (payload == null) {
      if (reloadOnFailure) {
        await _loadCourseMeta();
      }
      return false;
    }

    final requestId = ++_saveCourseDripRequestId;
    setState(() => _savingCourseDripAuthoring = true);
    try {
      final updated = await _studioRepo.updateCourseDripAuthoring(
        courseId,
        payload,
      );
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCourseDripRequestId,
        courseId: courseId,
      )) {
        return false;
      }
      setState(() {
        _courses = _adoptCourseById(_courses, updated);
        _courseDripMode = updated.dripAuthoring.mode;
        _courseCustomTimelineEntrySourceMode = null;
        _courseScheduleLocked = updated.dripAuthoring.scheduleLocked;
      });
      _invalidateCourseReadProviders();
      await _loadCourseMeta();
      if (!mounted || !context.mounted) {
        return true;
      }
      showSnack(context, 'Lektionsschema sparat.');
      return true;
    } catch (error, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _saveCourseDripRequestId,
        courseId: courseId,
      )) {
        return false;
      }
      if (_isCourseScheduleLockedError(error)) {
        if (mounted && context.mounted) {
          showSnack(context, _courseScheduleLockedMessage);
        }
        await _loadCourseMeta();
        return false;
      }
      _showFriendlyErrorSnack(
        'Kunde inte spara lektionsschema',
        error,
        stackTrace,
      );
      if (reloadOnFailure) {
        await _loadCourseMeta();
      }
      return false;
    } finally {
      if (mounted) {
        setState(() => _savingCourseDripAuthoring = false);
      }
    }
  }

  Future<void> _publishSelectedCourse() async {
    if (!_requireEditModeForMutation()) {
      return;
    }
    final courseId = _selectedCourseId;
    if (courseId == null || _publishingCourse) return;
    if (!await _maybeSaveLessonEdits()) return;
    if (!mounted) return;

    final requestId = ++_publishCourseRequestId;
    setState(() => _publishingCourse = true);
    try {
      final publishResult = await _studioRepo.publishCourse(courseId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _publishCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (!publishResult.isCompletedFor(courseId)) {
        throw StateError('Publiceringen kunde inte bekräftas av servern.');
      }
      _guardPublishSuccessSnack();
      _invalidatePublishedCourseReadProviders();
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Kursen är publicerad.');
      await _refreshPublishedCourseDetail(
        courseId: courseId,
        requestId: requestId,
      );
    } catch (e, stackTrace) {
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _publishCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (e is CoursePublishUncertainException) {
        if (mounted && context.mounted) {
          showSnack(context, e.message);
        }
        await _reconcilePublishStatus(courseId: courseId, requestId: requestId);
        return;
      }
      _showFriendlyErrorSnack('Kunde inte publicera kurs', e, stackTrace);
    } finally {
      if (mounted) setState(() => _publishingCourse = false);
    }
  }

  Future<void> _refreshPublishedCourseDetail({
    required String courseId,
    required int requestId,
  }) async {
    try {
      final refreshed = await _studioRepo.fetchCourseMeta(courseId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _publishCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (!mounted) {
        return;
      }
      setState(() {
        _courses = _adoptCourseById(_courses, refreshed);
        _courseTitleCtrl.text = refreshed.title;
        _courseSlugCtrl.text = refreshed.slug;
        final priceOre = refreshed.priceAmountCents;
        _coursePriceCtrl.text = priceOre == null
            ? ''
            : formatSekInputFromOre(priceOre);
        _courseDripMode = refreshed.dripAuthoring.mode;
        _courseCustomTimelineEntrySourceMode = null;
        _courseScheduleLocked = refreshed.dripAuthoring.scheduleLocked;
        _courseDripIntervalCtrl.text =
            refreshed.dripAuthoring.dripIntervalDays?.toString() ?? '';
        _courseCoverPath = refreshed.cover?.resolvedUrl;
      });
    } catch (_) {
    }
  }

  Future<void> _reconcilePublishStatus({
    required String courseId,
    required int requestId,
  }) async {
    try {
      final status = await _studioRepo.fetchCoursePublishStatus(courseId);
      if (_isStaleRequest(
        requestId: requestId,
        currentId: _publishCourseRequestId,
        courseId: courseId,
      )) {
        return;
      }
      if (!status.isCompletedFor(courseId)) {
        return;
      }
      _guardPublishSuccessSnack();
      _invalidatePublishedCourseReadProviders();
      if (mounted && context.mounted) {
        showSnack(context, 'Kursen är publicerad.');
      }
      await _refreshPublishedCourseDetail(
        courseId: courseId,
        requestId: requestId,
      );
    } catch (_) {
      return;
    }
  }

  Future<void> _handleCourseDripModeChanged(DripAuthoringMode? mode) async {
    if (mode == null || mode == _courseDripMode) {
      return;
    }
    if (mode == DripAuthoringMode.customLessonOffsets &&
        !_courseHasLessonsForCustomSchedule) {
      showSnack(context, _customScheduleLessonDependencyMessage);
      return;
    }
    final previousMode = _courseDripMode;
    if (mode == DripAuthoringMode.customLessonOffsets) {
      _ensureCourseCustomScheduleControllers();
    }
    if (!mounted) {
      return;
    }
    setState(() {
      _courseDripMode = mode;
      if (mode == DripAuthoringMode.customLessonOffsets &&
          previousMode != DripAuthoringMode.customLessonOffsets) {
        _courseCustomTimelineEntrySourceMode = previousMode;
      } else if (mode != DripAuthoringMode.customLessonOffsets) {
        _courseCustomTimelineEntrySourceMode = null;
      }
      if (mode == DripAuthoringMode.legacyUniformDrip &&
          _courseDripIntervalCtrl.text.trim().isEmpty) {
        _courseDripIntervalCtrl.text = '7';
      }
    });
    if (_shouldPersistDripModeChangeImmediately(mode)) {
      await _saveCourseDripAuthoring(reloadOnFailure: true);
    }
  }

  bool _shouldPersistDripModeChangeImmediately(DripAuthoringMode mode) {
    return mode != DripAuthoringMode.customLessonOffsets;
  }

  Widget _buildCustomScheduleSummaryChip(
    BuildContext context, {
    required IconData icon,
    required String label,
  }) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(16),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 16, color: theme.colorScheme.primary),
          const SizedBox(width: 8),
          Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildCustomCourseTimelineRow(
    BuildContext context,
    _CustomScheduleTimelineRowState rowState,
    int rowCount,
  ) {
    final theme = Theme.of(context);
    final isFirst = rowState.isFirst;
    final isLast = rowState.index == rowCount - 1;
    final isLocked = _courseScheduleControlsDisabled;
    final cardColor = isLocked
        ? theme.colorScheme.surfaceContainerHighest.withValues(alpha: 0.72)
        : theme.colorScheme.surface;
    final borderColor = rowState.errorText != null
        ? theme.colorScheme.error
        : (isFirst
              ? theme.colorScheme.primary.withValues(alpha: 0.42)
              : theme.colorScheme.outlineVariant);
    final timelineColor = isFirst
        ? theme.colorScheme.primary
        : theme.colorScheme.outlineVariant;
    final controller = _customScheduleControllerForLesson(
      rowState.lesson,
      rowState.index,
    );
    final note = isFirst
        ? (_courseScheduleLocked &&
                  rowState.unlockOffsetDays != null &&
                  rowState.unlockOffsetDays! > 0
              ? _courseById(
                  _selectedCourseId,
                )?.dripAuthoring.presentation.optional('first_remaining_lesson')
              : 'Första lektionen startar direkt.')
        : 'Upplåsningen följer kursens ordning och kan inte gå bakåt.';

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 48,
          child: Column(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: timelineColor.withValues(alpha: isFirst ? 0.14 : 0.1),
                  border: Border.all(color: timelineColor),
                ),
                alignment: Alignment.center,
                child: Text(
                  '${rowState.displayPosition}',
                  style: theme.textTheme.labelLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: isFirst
                        ? theme.colorScheme.primary
                        : theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ),
              if (!isLast)
                Container(
                  width: 2,
                  height: 92,
                  margin: const EdgeInsets.symmetric(vertical: 8),
                  color: timelineColor.withValues(alpha: 0.4),
                ),
            ],
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Container(
            key: ValueKey<String>(
              'course-custom-timeline-row-${rowState.lesson.id}',
            ),
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: cardColor,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: borderColor),
            ),
            child: LayoutBuilder(
              builder: (context, constraints) {
                final useVerticalLayout = constraints.maxWidth < 720;
                final metadata = Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 6,
                          ),
                          decoration: BoxDecoration(
                            color: theme.colorScheme.primary.withValues(
                              alpha: isFirst ? 0.14 : 0.08,
                            ),
                            borderRadius: BorderRadius.circular(999),
                          ),
                          child: Text(
                            isFirst
                                ? 'Startpunkt'
                                : 'Lektion ${rowState.displayPosition}',
                            style: theme.textTheme.labelMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                              color: theme.colorScheme.primary,
                            ),
                          ),
                        ),
                        Container(
                          key: ValueKey<String>(
                            'course-custom-day-label-${rowState.lesson.id}',
                          ),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 6,
                          ),
                          decoration: BoxDecoration(
                            color: theme.colorScheme.secondary.withValues(
                              alpha: 0.12,
                            ),
                            borderRadius: BorderRadius.circular(999),
                          ),
                          child: Text(
                            rowState.dayLabel,
                            style: theme.textTheme.labelMedium?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                    gap8,
                    Text(
                      rowState.lesson.lessonTitle.isEmpty
                          ? 'Lektion ${rowState.displayPosition}'
                          : rowState.lesson.lessonTitle,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    gap4,
                    if (note != null)
                      Text(
                        note,
                        key: isFirst
                            ? const ValueKey<String>(
                                'course-custom-first-lesson-note',
                              )
                            : null,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: isFirst
                              ? theme.colorScheme.primary
                              : theme.colorScheme.onSurfaceVariant,
                          fontWeight: isFirst
                              ? FontWeight.w700
                              : FontWeight.w500,
                        ),
                      ),
                  ],
                );
                final field = SizedBox(
                  width: useVerticalLayout ? double.infinity : 220,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      TextField(
                        key: ValueKey<String>(
                          'course-custom-offset-${rowState.lesson.id}',
                        ),
                        controller: controller,
                        readOnly: isLocked,
                        keyboardType: const TextInputType.numberWithOptions(
                          signed: true,
                        ),
                        inputFormatters: [_courseCustomScheduleInputFormatter],
                        decoration: InputDecoration(
                          labelText: 'Upplåses dag',
                          helperText: isFirst
                              ? 'Dag 0 är kursstart.'
                              : 'Ange samma dag eller senare än föregående lektion.',
                        ),
                      ),
                      if (rowState.errorText != null) ...[
                        gap4,
                        Text(
                          rowState.errorText!,
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: theme.colorScheme.error,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ],
                  ),
                );

                if (useVerticalLayout) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [metadata, gap12, field],
                  );
                }

                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: metadata),
                    const SizedBox(width: 16),
                    field,
                  ],
                );
              },
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildCustomCourseScheduleFields(BuildContext context) {
    final theme = Theme.of(context);
    if (_lessonsLoading) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: 8),
        child: Row(
          children: [
            SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            SizedBox(width: 12),
            Expanded(child: Text('Laddar lektionsordning...')),
          ],
        ),
      );
    }
    if (_lessons.isEmpty) {
      return Text(
        _customScheduleLessonDependencyMessage,
        style: theme.textTheme.bodyMedium,
      );
    }

    _ensureCourseCustomScheduleControllers();
    final scheduleControllers = <TextEditingController>[
      for (var index = 0; index < _lessons.length; index += 1)
        _customScheduleControllerForLesson(_lessons[index], index),
    ];
    final scheduleListenable = Listenable.merge(scheduleControllers);
    return ListenableBuilder(
      listenable: scheduleListenable,
      builder: (context, child) {
        final rowStates = _buildCustomScheduleTimelineRowStates();
        final summary = _buildCustomScheduleSummaryState(rowStates);
        final transitionText = _customTimelineTransitionExplanationText();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (transitionText != null) ...[
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: theme.colorScheme.primary.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(
                    color: theme.colorScheme.primary.withValues(alpha: 0.18),
                  ),
                ),
                child: Text(
                  transitionText,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              gap12,
            ],
            Text(
              'Bygg kursens tidslinje genom att ange hur många dagar efter kursstart varje lektion blir tillgänglig. Ordningen följer lektionerna och kan inte minska.',
              style: theme.textTheme.bodyMedium,
            ),
            gap12,
            Container(
              key: const ValueKey<String>('course-custom-summary'),
              width: double.infinity,
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: theme.colorScheme.surfaceContainerHighest.withValues(
                  alpha: 0.55,
                ),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: theme.colorScheme.outlineVariant),
              ),
              child: Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  _buildCustomScheduleSummaryChip(
                    context,
                    icon: Icons.format_list_numbered,
                    label: _lessonCountLabel(summary.lessonCount),
                  ),
                  _buildCustomScheduleSummaryChip(
                    context,
                    icon: Icons.play_circle_outline,
                    label: 'Start: ${summary.startLabel}',
                  ),
                  _buildCustomScheduleSummaryChip(
                    context,
                    icon: Icons.flag_outlined,
                    label: 'Sista lektionen: ${summary.lastLessonLabel}',
                  ),
                ],
              ),
            ),
            gap16,
            for (var index = 0; index < rowStates.length; index += 1) ...[
              _buildCustomCourseTimelineRow(
                context,
                rowStates[index],
                rowStates.length,
              ),
              if (index < rowStates.length - 1) gap12,
            ],
          ],
        );
      },
    );
  }

  Widget _buildCourseScheduleAuthoring(BuildContext context) {
    final theme = Theme.of(context);
    final availableModes = _availableCourseDripModes();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        DropdownButtonFormField<DripAuthoringMode>(
          key: ValueKey<String>('course-drip-mode-${_courseDripMode.apiValue}'),
          isExpanded: true,
          initialValue: _courseDripMode,
          items: availableModes
              .map(
                (mode) => DropdownMenuItem<DripAuthoringMode>(
                  value: mode,
                  child: Text(_dripAuthoringModeLabel(mode)),
                ),
              )
              .toList(growable: false),
          onChanged: _courseScheduleControlsDisabled
              ? null
              : (mode) {
                  unawaited(_handleCourseDripModeChanged(mode));
                },
          decoration: const InputDecoration(labelText: 'Schema'),
        ),
        if (!_courseHasLessonsForCustomSchedule &&
            _courseDripMode != DripAuthoringMode.customLessonOffsets) ...[
          gap12,
          Text(
            _customScheduleLessonDependencyMessage,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
              fontWeight: FontWeight.w500,
            ),
          ),
        ],
        if (_courseScheduleLocked) ...[
          gap12,
          Text(
            _courseScheduleLockedMessage,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
        gap16,
        if (_courseDripMode == DripAuthoringMode.legacyUniformDrip) ...[
          TextField(
            key: const ValueKey<String>('course-legacy-interval-field'),
            controller: _courseDripIntervalCtrl,
            readOnly: _courseScheduleControlsDisabled,
            keyboardType: const TextInputType.numberWithOptions(),
            inputFormatters: [FilteringTextInputFormatter.digitsOnly],
            decoration: const InputDecoration(
              labelText: 'Antal dagar mellan lektioner',
              helperText: 'Ange ett heltal större än 0.',
            ),
          ),
        ],
        if (_courseDripMode == DripAuthoringMode.customLessonOffsets) ...[
          _buildCustomCourseScheduleFields(context),
        ],
        if (_courseDripMode == DripAuthoringMode.noDripImmediateAccess) ...[
          Text(
            'Alla lektioner blir tillgängliga direkt vid kursstart.',
            style: theme.textTheme.bodyMedium,
          ),
        ],
        gap16,
        GradientButton.icon(
          key: const ValueKey<String>('course-schedule-save-button'),
          onPressed: _courseScheduleSaveDisabled
              ? null
              : () {
                  unawaited(_saveCourseDripAuthoring());
                },
          icon: _savingCourseDripAuthoring
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.save_outlined),
          label: Text(
            _savingCourseDripAuthoring ? 'Sparar...' : 'Spara schema',
          ),
        ),
      ],
    );
  }

  Widget _buildCourseFamilyAuthoring(BuildContext context) {
    final selectedCourse = _courseById(_selectedCourseId);
    final selectedFamily = _selectedCourseFamilySummary();
    final currentFamily = _currentCourseFamily();
    final managedFamily = _managedCourseFamily();
    final theme = Theme.of(context);
    final availableFamilies = _courseFamilies;

    if (availableFamilies.isEmpty) {
      return const Text(
        'Skapa en kursfamilj innan du skapar kurser eller hanterar ordning.',
      );
    }

    final canManageFamily = !_lessonPreviewMode && !_updatingCourseFamily;
    final managedFamilyItems = <DropdownMenuItem<String>>[
      for (final family in availableFamilies)
        DropdownMenuItem<String>(
          value: family.id,
          child: Text(
            family.courseCount == 1
                ? family.name
                : '${family.name} · ${family.courseCount} kurser',
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
    ];
    final managedFamilyValue =
        managedFamilyItems.any((item) => item.value == managedFamily?.id)
        ? managedFamily?.id
        : (managedFamilyItems.isEmpty ? null : managedFamilyItems.first.value);
    final managedFamilySummaryText = managedFamily == null
        ? 'Välj en kursfamilj för att byta namn eller ta bort en tom familj.'
        : managedFamily.courseCount > 0
        ? 'Familjen innehåller ${managedFamily.courseCount == 1 ? '1 kurs' : '${managedFamily.courseCount} kurser'} och kan inte tas bort förrän den är tom.'
        : 'Tomma kursfamiljer kan tas bort.';

    if (selectedCourse == null || selectedFamily == null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Current Family: ${currentFamily?.name ?? _defaultCourseFamilyName}',
            style: theme.textTheme.bodyMedium,
          ),
          gap8,
          Text(
            'Manage Family: ${managedFamily?.name ?? _defaultCourseFamilyName}',
            style: theme.textTheme.bodyMedium,
          ),
          gap8,
          DropdownButtonFormField<String>(
            key: ValueKey<String>(
              'course_family_manage_target-${managedFamilyValue ?? 'none'}',
            ),
            isExpanded: true,
            initialValue: managedFamilyValue,
            decoration: const InputDecoration(labelText: 'Hantera kursfamilj'),
            selectedItemBuilder: (context) => availableFamilies
                .map((family) => _dropdownValueLabel(family.name))
                .toList(growable: false),
            items: managedFamilyItems,
            onChanged: canManageFamily && managedFamilyValue != null
                ? (value) {
                    if (value == null) return;
                    _handleManagedCourseFamilyChanged(value);
                  }
                : null,
          ),
          gap8,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final family in availableFamilies)
                Chip(
                  label: Text(
                    family.courseCount == 1
                        ? family.name
                        : '${family.name} · ${family.courseCount} kurser',
                  ),
                  backgroundColor: currentFamily?.id == family.id
                      ? theme.colorScheme.primary.withValues(alpha: 0.14)
                      : null,
                ),
            ],
          ),
          gap8,
          Text(managedFamilySummaryText, style: theme.textTheme.bodySmall),
          gap12,
          Text(
            'Skapa en kurs i en befintlig familj eller välj en kurs för att hantera ordning.',
            style: theme.textTheme.bodySmall,
          ),
        ],
      );
    }

    final canMutateFamily = !_lessonPreviewMode && !_updatingCourseFamily;
    final canMoveUp = canMutateFamily && selectedCourse.groupPosition > 0;
    final canMoveDown =
        canMutateFamily &&
        selectedCourse.groupPosition < selectedFamily.courses.length - 1;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Current Family: ${currentFamily?.name ?? _defaultCourseFamilyName}',
          style: theme.textTheme.bodyMedium,
        ),
        gap8,
        Text(
          'Manage Family: ${managedFamily?.name ?? _defaultCourseFamilyName}',
          style: theme.textTheme.bodyMedium,
        ),
        gap8,
        DropdownButtonFormField<String>(
          key: ValueKey<String>(
            'course_family_manage_target-${managedFamilyValue ?? 'none'}',
          ),
          isExpanded: true,
          initialValue: managedFamilyValue,
          decoration: const InputDecoration(labelText: 'Hantera kursfamilj'),
          selectedItemBuilder: (context) => availableFamilies
              .map((family) => _dropdownValueLabel(family.name))
              .toList(growable: false),
          items: managedFamilyItems,
          onChanged: canManageFamily && managedFamilyValue != null
              ? (value) {
                  if (value == null) return;
                  _handleManagedCourseFamilyChanged(value);
                }
              : null,
        ),
        gap8,
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final family in availableFamilies)
              Chip(
                label: Text(
                  family.courseCount == 1
                      ? family.name
                      : '${family.name} · ${family.courseCount} kurser',
                ),
                backgroundColor: currentFamily?.id == family.id
                    ? theme.colorScheme.primary.withValues(alpha: 0.14)
                    : null,
              ),
          ],
        ),
        gap8,
        Text(managedFamilySummaryText, style: theme.textTheme.bodySmall),
        gap8,
        Text(
          'Stage: ${_coursePositionSummary(selectedCourse)}',
          style: theme.textTheme.bodyMedium,
        ),
        gap12,
        Text('Family sequence', style: theme.textTheme.labelLarge),
        gap8,
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final course in selectedFamily.courses)
              if (course.title.trim().isNotEmpty)
                Chip(
                  label: Text(
                    '${_courseStepLabel(course.groupPosition)} · ${course.title.trim()}',
                  ),
                  backgroundColor: course.id == selectedCourse.id
                      ? theme.colorScheme.primary.withValues(alpha: 0.14)
                      : null,
                  side: BorderSide(
                    color: course.id == selectedCourse.id
                        ? theme.colorScheme.primary.withValues(alpha: 0.35)
                        : theme.colorScheme.outline.withValues(alpha: 0.2),
                  ),
                ),
          ],
        ),
        gap12,
        Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            OutlinedButton.icon(
              key: const ValueKey<String>('course_family_move_up_button'),
              onPressed: canMoveUp
                  ? () => _reorderSelectedCourseWithinFamily(
                      selectedCourse.groupPosition - 1,
                    )
                  : null,
              icon: const Icon(Icons.arrow_upward),
              label: const Text('Flytta upp'),
            ),
            OutlinedButton.icon(
              key: const ValueKey<String>('course_family_move_down_button'),
              onPressed: canMoveDown
                  ? () => _reorderSelectedCourseWithinFamily(
                      selectedCourse.groupPosition + 1,
                    )
                  : null,
              icon: const Icon(Icons.arrow_downward),
              label: const Text('Flytta ned'),
            ),
          ],
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    _logCourseEditorBuildLifecycle(
      _checking
          ? 'checking'
          : _allowed
          ? 'allowed'
          : 'blocked',
    );
    if (_checking) {
      return AppScaffold(
        title: 'Kursstudio',
        logoSize: 0,
        showHomeAction: false,
        onBack: () => context.goNamed(AppRoute.teacherHome),
        maxContentWidth: 1920,
        contentPadding: EdgeInsets.zero,
        actions: [TopNavActionButtons()],
        body: Center(child: CircularProgressIndicator()),
      );
    }
    if (!_allowed) {
      return AppScaffold(
        title: 'Kursstudio',
        logoSize: 0,
        showHomeAction: false,
        onBack: () => context.goNamed(AppRoute.teacherHome),
        maxContentWidth: 1920,
        contentPadding: EdgeInsets.zero,
        actions: const [TopNavActionButtons()],
        body: Center(
          child: GlassCard(
            padding: const EdgeInsets.all(32),
            borderRadius: BorderRadius.circular(24),
            opacity: 0.18,
            child: const Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.lock_outline, size: 48),
                SizedBox(height: 16),
                Text(
                  'Endast certifierade lärare har åtkomst till kurseditorn.',
                  textAlign: TextAlign.center,
                ),
              ],
            ),
          ),
        ),
      );
    }
    final uploadJobs = ref.watch(studioUploadQueueProvider);
    final lessonUploadJobs = _selectedLessonId == null
        ? const <UploadJob>[]
        : (uploadJobs.where((job) => job.lessonId == _selectedLessonId).toList()
            ..sort((a, b) => b.createdAt.compareTo(a.createdAt)));
    final wavLessonId = _selectedLessonId;
    final wavCourseId = _lessonCourseId(_selectedLessonId);

    final courseItems = _courseDropdownItems();
    final selectedCourseInItems =
        _selectedCourseId != null &&
        courseItems.any((item) => item.value == _selectedCourseId);
    final selectedCourseValue = selectedCourseInItems
        ? _selectedCourseId
        : null;
    final lessonsLoadError = _lessonsLoadError;
    final mediaStatus = _mediaStatus;
    final downloadStatus = _downloadStatus;
    final mediaLoadError = _mediaLoadError;
    final treePresentation = _treeBuildResult == null
        ? const CourseEditorTreePresentation.empty()
        : CourseEditorTreePresentation.fromTree(
            _treeBuildResult!.tree,
            expansionState: _currentLessonExpansionState,
          );
    final lessonRows = treePresentation.lessonRows;

    final editorContent = LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 1200;
        final editorHeight = max(420.0, constraints.maxHeight * 0.55);

        final panel = Scrollbar(
          controller: _panelScrollController,
          thumbVisibility: isWide,
          child: SingleChildScrollView(
            controller: _panelScrollController,
            padding: p16,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _SectionCard(
                  title: 'Course Family',
                  actions: [
                    OutlinedButton.icon(
                      onPressed:
                          _creatingCourseFamily ||
                              _updatingCourseFamily ||
                              _lessonPreviewMode
                          ? null
                          : _promptCreateCourseFamily,
                      icon: _creatingCourseFamily
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.create_new_folder_outlined),
                      label: Text(
                        _creatingCourseFamily ? 'Skapar...' : 'Skapa familj',
                      ),
                    ),
                    OutlinedButton.icon(
                      key: const ValueKey<String>(
                        'course_family_rename_button',
                      ),
                      onPressed:
                          _updatingCourseFamily ||
                              _creatingCourseFamily ||
                              _lessonPreviewMode ||
                              _managedCourseFamily() == null
                          ? null
                          : _renameManagedCourseFamily,
                      icon: const Icon(Icons.edit_outlined),
                      label: const Text('Byt namn'),
                    ),
                    OutlinedButton.icon(
                      key: const ValueKey<String>(
                        'course_family_delete_button',
                      ),
                      onPressed:
                          _updatingCourseFamily ||
                              _creatingCourseFamily ||
                              _lessonPreviewMode ||
                              _managedCourseFamily() == null ||
                              _managedCourseFamily()!.courseCount > 0
                          ? null
                          : _deleteManagedCourseFamily,
                      icon: const Icon(Icons.delete_outline),
                      label: const Text('Ta bort'),
                    ),
                  ],
                  child: _buildCourseFamilyAuthoring(context),
                ),
                gap12,
                _SectionCard(
                  title: 'Välj kurs',
                  actions: [
                    OutlinedButton.icon(
                      onPressed:
                          _creatingCourse ||
                              _lessonPreviewMode ||
                              _courseFamilies.isEmpty
                          ? null
                          : _promptCreateCourse,
                      icon: _creatingCourse
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.add),
                      label: const Text('Skapa kurs'),
                    ),
                  ],
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      DropdownButtonFormField<String>(
                        key: ValueKey(
                          'course-${selectedCourseValue ?? 'none'}',
                        ),
                        isExpanded: true,
                        initialValue: selectedCourseValue,
                        items: courseItems,
                        onChanged: (value) async {
                          if (value == _selectedCourseId) return;
                          final canSwitch = await _maybeSaveLessonEdits();
                          if (!canSwitch || !mounted) return;
                          setState(() {
                            _prepareCourseBoundarySelection(courseId: value);
                          });
                          await _loadCourseMeta();
                          await _loadLessons(preserveSelection: false);
                        },
                        decoration: const InputDecoration(
                          hintText: 'Välj kurs',
                        ),
                      ),
                      if (courseItems.isEmpty) ...[
                        gap8,
                        Text(
                          _courseFamilies.isEmpty
                              ? 'Skapa en kursfamilj först. Kurser kan bara skapas i en befintlig familj.'
                              : 'Inga kurser i vald kursfamilj.',
                        ),
                      ],
                    ],
                  ),
                ),
                if (_selectedCourseId != null) ...[
                  gap12,
                  if (_specialOfferPackageDescriptionNeedsUpdate) ...[
                    _buildSpecialOfferPackageDescriptionUpdateBanner(context),
                    gap12,
                  ],
                  _SectionCard(
                    title: 'Kursinformation',
                    child: _courseMetaLoading
                        ? const Padding(
                            padding: EdgeInsets.all(12),
                            child: Center(child: CircularProgressIndicator()),
                          )
                        : Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              TextField(
                                controller: _courseTitleCtrl,
                                readOnly: _lessonPreviewMode,
                                decoration: const InputDecoration(
                                  labelText: 'Titel',
                                ),
                              ),
                              gap12,
                              _buildCourseCoverAndDescriptionEditor(context),
                              gap12,
                              TextField(
                                controller: _coursePriceCtrl,
                                readOnly: _lessonPreviewMode,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                                decoration: const InputDecoration(
                                  labelText: 'Pris (SEK)',
                                ),
                              ),
                              gap16,
                              Wrap(
                                spacing: 12,
                                runSpacing: 8,
                                children: [
                                  GradientButton.icon(
                                    onPressed:
                                        _savingCourseMeta || _lessonPreviewMode
                                        ? null
                                        : _saveCourseMeta,
                                    icon: _savingCourseMeta
                                        ? const SizedBox(
                                            width: 16,
                                            height: 16,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          )
                                        : const Icon(Icons.save_outlined),
                                    label: const Text('Spara kurs'),
                                  ),
                                  OutlinedButton.icon(
                                    onPressed:
                                        _publishingCourse ||
                                            _savingCourseMeta ||
                                            _lessonPreviewMode
                                        ? null
                                        : _publishSelectedCourse,
                                    icon: _publishingCourse
                                        ? const SizedBox(
                                            width: 16,
                                            height: 16,
                                            child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          )
                                        : const Icon(Icons.publish_outlined),
                                    label: Text(
                                      _publishingCourse
                                          ? 'Publicerar...'
                                          : 'Publicera kurs',
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                  ),
                  gap12,
                  _SectionCard(
                    title: 'Lektionsschema',
                    child: _courseMetaLoading
                        ? const Padding(
                            padding: EdgeInsets.all(12),
                            child: Center(child: CircularProgressIndicator()),
                          )
                        : _buildCourseScheduleAuthoring(context),
                  ),
                ],
                gap16,
                if (_selectedCourseId != null) ...[
                  Builder(
                    builder: (context) {
                      final course = _courses.cast<CourseStudio?>().firstWhere(
                        (c) => c!.id == _selectedCourseId,
                        orElse: () => null,
                      );
                      final family = course == null
                          ? null
                          : _courseFamilies
                                .cast<CourseFamilyStudio?>()
                                .firstWhere(
                                  (f) => f!.id == course.courseGroupId,
                                  orElse: () => null,
                                );
                      if (course == null || family == null) {
                        return const SizedBox.shrink();
                      }
                      final auth = ref.read(authControllerProvider);
                      return StudioAssessmentEditorRow(
                        courseId: course.id,
                        familyTeacherId: family.teacherId,
                        currentUserId:
                            auth.sessionUserId ?? auth.profile?.id ?? '',
                        courseTitle: course.title,
                        requiredEnrollmentSource:
                            course.requiredEnrollmentSource,
                      );
                    },
                  ),
                  gap16,
                ],
                _SectionCard(
                  title: 'Lektioner i kursen',
                  actions: [
                    if (_selectedCourseId != null) ...[
                      IconButton(
                        tooltip: 'Expandera alla lektioner',
                        onPressed: lessonRows.isEmpty || _lessonsLoading
                            ? null
                            : _expandAllLessons,
                        icon: const Icon(Icons.unfold_more),
                      ),
                      IconButton(
                        tooltip: 'Fäll ihop alla lektioner',
                        onPressed: lessonRows.isEmpty || _lessonsLoading
                            ? null
                            : _collapseAllLessons,
                        icon: const Icon(Icons.unfold_less),
                      ),
                      OutlinedButton.icon(
                        onPressed: _lessonActionBusy || _lessonPreviewMode
                            ? null
                            : _promptCreateLesson,
                        icon: const Icon(Icons.add),
                        label: const Text('Lägg till lektion'),
                      ),
                    ],
                  ],
                  child: _selectedCourseId == null
                      ? const Text('Välj en kurs för att hantera lektioner.')
                      : Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (lessonsLoadError != null) ...[
                              Text(
                                lessonsLoadError,
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(
                                      color: Theme.of(
                                        context,
                                      ).colorScheme.error,
                                    ),
                              ),
                              TextButton(
                                onPressed: _lessonsLoading
                                    ? null
                                    : () => _loadLessons(
                                        preserveSelection: true,
                                        mergeResults: true,
                                      ),
                                child: const Text('Försök igen'),
                              ),
                              gap8,
                            ],
                            if (_lessonsLoading)
                              const Padding(
                                padding: EdgeInsets.all(12),
                                child: Center(
                                  child: CircularProgressIndicator(),
                                ),
                              )
                            else ...[
                              if (lessonRows.isNotEmpty) ...[
                                ReorderableListView.builder(
                                  shrinkWrap: true,
                                  physics: const NeverScrollableScrollPhysics(),
                                  itemCount: lessonRows.length,
                                  onReorder: _handleLessonReorder,
                                  buildDefaultDragHandles: false,
                                  padding: const EdgeInsets.symmetric(
                                    vertical: 4,
                                  ),
                                  itemBuilder: (context, index) {
                                    final lesson = lessonRows[index];
                                    final lessonId = lesson.lessonId;
                                    return Padding(
                                      key: ValueKey(lessonId),
                                      padding: const EdgeInsets.symmetric(
                                        vertical: 4,
                                      ),
                                      child: _buildLessonListTile(
                                        context,
                                        lesson,
                                        index: index,
                                        exercises: treePresentation
                                            .exerciseRowsForLesson(lessonId),
                                      ),
                                    );
                                  },
                                ),
                              ],
                              if (!isWide && _selectedCourseId != null) ...[
                                gap12,
                                StudioLessonEditorWidthGate(
                                  minHeight: editorHeight + 180,
                                  builder: (context) =>
                                      _buildNarrowLessonEditorSurface(
                                        context,
                                        editorHeight: editorHeight,
                                      ),
                                ),
                              ],
                              if (lessonRows.isEmpty)
                                Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    const Text('Inga lektioner ännu.'),
                                    gap8,
                                    OutlinedButton.icon(
                                      onPressed:
                                          _lessonActionBusy ||
                                              _lessonPreviewMode
                                          ? null
                                          : _promptCreateLesson,
                                      icon: const Icon(Icons.add),
                                      label: const Text('Lägg till lektion'),
                                    ),
                                  ],
                                )
                              else ...[
                                Builder(
                                  builder: (context) {
                                    return Padding(
                                      padding: const EdgeInsets.only(top: 4),
                                      child: Text(
                                        'Använd verktygsfältet ovan för bild, video och ljud. PDF laddas upp via knappen Infoga PDF.',
                                        style: Theme.of(
                                          context,
                                        ).textTheme.bodySmall,
                                      ),
                                    );
                                  },
                                ),
                                if (!_isExerciseEditorTarget &&
                                    lessonUploadJobs.isNotEmpty) ...[
                                  gap8,
                                  Column(
                                    children: [
                                      for (final job in lessonUploadJobs)
                                        _buildUploadJobCard(job),
                                    ],
                                  ),
                                ],
                                if (mediaStatus != null) ...[
                                  gap8,
                                  Text(mediaStatus),
                                ],
                                if (downloadStatus != null) ...[
                                  gap4,
                                  Text(
                                    downloadStatus,
                                    style: Theme.of(context).textTheme.bodySmall
                                        ?.copyWith(
                                          color: Theme.of(
                                            context,
                                          ).colorScheme.secondary,
                                        ),
                                  ),
                                ],
                                if (mediaLoadError != null) ...[
                                  gap8,
                                  Text(
                                    mediaLoadError,
                                    style: Theme.of(context).textTheme.bodySmall
                                        ?.copyWith(
                                          color: Theme.of(
                                            context,
                                          ).colorScheme.error,
                                        ),
                                  ),
                                  TextButton(
                                    onPressed: _mediaLoading
                                        ? null
                                        : () => _isExerciseEditorTarget
                                              ? _loadExerciseMedia()
                                              : _loadLessonMedia(),
                                    child: const Text('Försök igen'),
                                  ),
                                ],
                                if (!_lessonPreviewMode &&
                                    !_isExerciseEditorTarget &&
                                    _selectedLessonId != null) ...[
                                  gap12,
                                  WavUploadCard(
                                    key: ValueKey(
                                      'wav-${wavLessonId ?? 'none'}-${wavCourseId ?? 'none'}',
                                    ),
                                    courseId: wavCourseId,
                                    lessonId: wavLessonId,
                                    onMediaUpdated: _loadLessonMedia,
                                  ),
                                ],
                                const Divider(height: 24),
                                if (_mediaLoading)
                                  const Padding(
                                    padding: EdgeInsets.all(12),
                                    child: Center(
                                      child: CircularProgressIndicator(),
                                    ),
                                  )
                                else if (_selectedEditorTargetId == null)
                                  const Text(
                                    'Välj en lektion för att hantera media.',
                                  )
                                else if (_isExerciseEditorTarget)
                                  _buildExerciseMediaList(context)
                                else if (_lessonMedia.isEmpty)
                                  const Text('Inget media uppladdat ännu.')
                                else
                                  SizedBox(
                                    height: 260,
                                    child: ReorderableListView.builder(
                                      itemCount: _lessonMedia.length,
                                      onReorder: _handleMediaReorder,
                                      buildDefaultDragHandles: false,
                                      padding: const EdgeInsets.symmetric(
                                        vertical: 4,
                                      ),
                                      itemBuilder: (context, index) {
                                        final media = _lessonMedia[index];
                                        final theme = Theme.of(context);
                                        final kind = media.mediaType;
                                        final position = media.position;
                                        final isWavMedia = _isWavMedia(media);
                                        final mediaState = media.state;
                                        final previewStatus =
                                            _previewStatusForMedia(media);
                                        final usesAuthoritativeStatus =
                                            _requiresAuthoritativeEditorReadiness(
                                              media,
                                            );
                                        final statusKey =
                                            usesAuthoritativeStatus
                                            ? switch (previewStatus?.state ??
                                                  LessonMediaPreviewState
                                                      .loading) {
                                                LessonMediaPreviewState.ready =>
                                                  'ready',
                                                LessonMediaPreviewState
                                                    .failed =>
                                                  'failed',
                                                LessonMediaPreviewState
                                                    .pending =>
                                                  'processing',
                                                LessonMediaPreviewState
                                                    .loading =>
                                                  mediaState != 'ready' &&
                                                          mediaState != 'failed'
                                                      ? 'processing'
                                                      : 'checking',
                                              }
                                            : mediaState == 'ready'
                                            ? 'ready'
                                            : mediaState == 'failed'
                                            ? 'failed'
                                            : 'processing';
                                        final statusColor = statusKey == 'ready'
                                            ? theme.colorScheme.primary
                                            : statusKey == 'failed'
                                            ? theme.colorScheme.error
                                            : theme.colorScheme.secondary;
                                        final statusLabel = _mediaStatusLabel(
                                          statusKey,
                                        );
                                        final mediaId = media.lessonMediaId;
                                        final canDeleteMedia =
                                            !_lessonPreviewMode;
                                        final canPreview =
                                            _canPreviewLessonMedia(
                                              media: media,
                                              isWavMedia: isWavMedia,
                                            );
                                        final fileName = _fileNameFromMedia(
                                          media,
                                        );
                                        final canInsertIntoLesson =
                                            !_lessonPreviewMode &&
                                            _canInsertLessonMedia(media);
                                        final isDocument = _isDocumentMedia(
                                          media,
                                        );
                                        final canDownload =
                                            !isWavMedia &&
                                            _hasCanonicalDeliveryMedia(media);

                                        Widget leading;
                                        leading = ClipRRect(
                                          borderRadius: const BorderRadius.all(
                                            Radius.circular(8),
                                          ),
                                          child: SizedBox.square(
                                            dimension: 48,
                                            child: LessonMediaPreview(
                                              lessonMediaId: mediaId,
                                              mediaType: kind,
                                              hydrationListenable:
                                                  _previewHydrationController,
                                            ),
                                          ),
                                        );

                                        return Padding(
                                          key: ValueKey(mediaId),
                                          padding: const EdgeInsets.only(
                                            bottom: 8,
                                          ),
                                          child: GlassCard(
                                            padding: EdgeInsets.zero,
                                            borderRadius: BorderRadius.circular(
                                              16,
                                            ),
                                            opacity: 0.16,
                                            borderColor: Colors.white
                                                .withValues(alpha: 0.28),
                                            child: Column(
                                              mainAxisSize: MainAxisSize.min,
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                                ListTile(
                                                  onTap:
                                                      isDocument &&
                                                          canInsertIntoLesson
                                                      ? () =>
                                                            _insertMediaIntoLesson(
                                                              media,
                                                            )
                                                      : canPreview
                                                      ? () =>
                                                            _handleMediaPreviewTap(
                                                              media,
                                                            )
                                                      : null,
                                                  leading: SizedBox(
                                                    width: 64,
                                                    child: Center(
                                                      child: leading,
                                                    ),
                                                  ),
                                                  title: Text(
                                                    fileName,
                                                    maxLines: 1,
                                                    overflow:
                                                        TextOverflow.ellipsis,
                                                  ),
                                                  subtitle: Column(
                                                    crossAxisAlignment:
                                                        CrossAxisAlignment
                                                            .start,
                                                    mainAxisSize:
                                                        MainAxisSize.min,
                                                    children: [
                                                      Wrap(
                                                        spacing: 6,
                                                        runSpacing: 4,
                                                        crossAxisAlignment:
                                                            WrapCrossAlignment
                                                                .center,
                                                        children: [
                                                          Chip(
                                                            label: Text(
                                                              statusLabel,
                                                            ),
                                                            visualDensity:
                                                                VisualDensity
                                                                    .compact,
                                                            backgroundColor:
                                                                statusColor
                                                                    .withValues(
                                                                      alpha:
                                                                          0.14,
                                                                    ),
                                                            side: BorderSide(
                                                              color: statusColor
                                                                  .withValues(
                                                                    alpha: 0.35,
                                                                  ),
                                                            ),
                                                            labelStyle: theme
                                                                .textTheme
                                                                .labelSmall
                                                                ?.copyWith(
                                                                  color:
                                                                      statusColor,
                                                                  fontWeight:
                                                                      FontWeight
                                                                          .w600,
                                                                ),
                                                          ),
                                                        ],
                                                      ),
                                                      Text(
                                                        'Lektionsmedia',
                                                        style: Theme.of(
                                                          context,
                                                        ).textTheme.labelSmall,
                                                      ),
                                                      Text(
                                                        'Position $position • ${kind.toUpperCase()}',
                                                        style: Theme.of(
                                                          context,
                                                        ).textTheme.labelSmall,
                                                      ),
                                                      Text(
                                                        _pipelineLabel(
                                                          mediaState,
                                                        ),
                                                        style: Theme.of(
                                                          context,
                                                        ).textTheme.labelSmall,
                                                      ),
                                                    ],
                                                  ),
                                                  trailing: TooltipVisibility(
                                                    visible: false,
                                                    child: Wrap(
                                                      spacing: 4,
                                                      crossAxisAlignment:
                                                          WrapCrossAlignment
                                                              .center,
                                                      children: [
                                                        IconButton(
                                                          tooltip:
                                                              'Infoga i lektionen',
                                                          icon: Icon(
                                                            _isImageMedia(media)
                                                                ? Icons
                                                                      .add_photo_alternate_outlined
                                                                : isDocument
                                                                ? Icons
                                                                      .picture_as_pdf_outlined
                                                                : kind ==
                                                                      'video'
                                                                ? Icons
                                                                      .movie_creation_outlined
                                                                : Icons
                                                                      .audiotrack_outlined,
                                                          ),
                                                          onPressed:
                                                              canInsertIntoLesson
                                                              ? () =>
                                                                    _insertMediaIntoLesson(
                                                                      media,
                                                                    )
                                                              : null,
                                                        ),
                                                        if (kind == 'audio')
                                                          IconButton(
                                                            tooltip: 'Byt ljud',
                                                            icon: const Icon(
                                                              Icons.sync,
                                                            ),
                                                            onPressed:
                                                                _lessonPreviewMode
                                                                ? null
                                                                : () =>
                                                                      _replaceAudioMedia(
                                                                        media,
                                                                        index,
                                                                      ),
                                                          ),
                                                        IconButton(
                                                          tooltip: 'Ladda ner',
                                                          icon: const Icon(
                                                            Icons
                                                                .download_outlined,
                                                          ),
                                                          onPressed: canDownload
                                                              ? () =>
                                                                    _downloadMedia(
                                                                      media,
                                                                    )
                                                              : null,
                                                        ),
                                                        IconButton(
                                                          tooltip:
                                                              'Radera permanent',
                                                          icon: const Icon(
                                                            Icons
                                                                .delete_forever_outlined,
                                                          ),
                                                          onPressed:
                                                              canDeleteMedia
                                                              ? () =>
                                                                    _deleteMedia(
                                                                      media,
                                                                    )
                                                              : null,
                                                        ),
                                                        if (!_lessonPreviewMode)
                                                          ReorderableDragStartListener(
                                                            index: index,
                                                            child: const Icon(
                                                              Icons
                                                                  .drag_handle_rounded,
                                                            ),
                                                          ),
                                                      ],
                                                    ),
                                                  ),
                                                ),
                                                if (kind == 'video')
                                                  Padding(
                                                    padding:
                                                        const EdgeInsets.fromLTRB(
                                                          96,
                                                          0,
                                                          16,
                                                          12,
                                                        ),
                                                    child: LessonVideoOrientationToggle(
                                                      mediaType: kind,
                                                      value:
                                                          media
                                                              .displayOrientation ??
                                                          LessonVideoDisplayOrientation
                                                              .landscape,
                                                      enabled:
                                                          !_lessonPreviewMode,
                                                      updating:
                                                          _lessonMediaOrientationUpdating
                                                              .contains(
                                                                mediaId,
                                                              ),
                                                      onChanged:
                                                          (
                                                            orientation,
                                                          ) => unawaited(
                                                            _updateLessonMediaDisplayOrientation(
                                                              media,
                                                              orientation,
                                                            ),
                                                          ),
                                                    ),
                                                  ),
                                              ],
                                            ),
                                          ),
                                        );
                                      },
                                    ),
                                  ),
                              ],
                            ],
                          ],
                        ),
                ),
              ],
            ),
          ),
        );

        if (!isWide) return panel;

        final panelWidth = min(460.0, max(340.0, constraints.maxWidth * 0.34));

        return Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(width: panelWidth, child: panel),
              const SizedBox(width: 16),
              Expanded(
                child: StudioLessonEditorWidthGate(
                  builder: (context) => _buildLessonEditorWorkspace(context),
                ),
              ),
            ],
          ),
        );
      },
    );

    return AppScaffold(
      title: 'Kursstudio',
      logoSize: 0,
      showHomeAction: false,
      onBack: () => context.goNamed(AppRoute.teacherHome),
      maxContentWidth: 1920,
      contentPadding: EdgeInsets.zero,
      useBasePage: false,
      actions: const [TopNavActionButtons()],
      body: editorContent,
    );
  }
}

class _SectionCard extends StatelessWidget {
  final String title;
  final Widget child;
  final List<Widget>? actions;
  const _SectionCard({required this.title, required this.child, this.actions});

  @override
  Widget build(BuildContext context) {
    final sectionActions = actions;
    return GlassCard(
      padding: p16,
      borderRadius: BorderRadius.circular(20),
      opacity: 0.18,
      borderColor: Colors.white.withValues(alpha: 0.35),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final titleText = Text(
                title,
                style: Theme.of(
                  context,
                ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
              );
              if (sectionActions == null || sectionActions.isEmpty) {
                return titleText;
              }

              final actionsWrap = Wrap(
                spacing: 8,
                runSpacing: 8,
                children: sectionActions,
              );
              final stackHeader = constraints.maxWidth < 520;
              if (stackHeader) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [titleText, gap8, actionsWrap],
                );
              }

              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: titleText),
                  const SizedBox(width: 12),
                  Flexible(
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: actionsWrap,
                    ),
                  ),
                ],
              );
            },
          ),
          gap12,
          child,
        ],
      ),
    );
  }
}
