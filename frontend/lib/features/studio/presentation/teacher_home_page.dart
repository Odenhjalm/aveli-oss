import 'dart:async';
import 'package:dio/dio.dart';
import 'package:aveli/features/offers/data/education_offer_facts.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_extras.dart';
import 'package:aveli/features/editor/widgets/file_picker_web.dart'
    as web_picker;
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_freshness.dart';
import 'package:aveli/features/studio/data/offer_campaign_models.dart';
import 'package:aveli/features/studio/data/offer_campaign_repository.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/presentation/offer_campaign_panel.dart';
import 'package:aveli/features/studio/presentation/widgets/special_offer_image_preview.dart';
import 'package:aveli/features/studio/presentation/widgets/special_offer_package_description_editor.dart';
import 'package:aveli/features/studio/presentation/widgets/teacher_active_offer_links_panel.dart';
import 'package:aveli/features/studio/presentation/widgets/teacher_classroom_entry_section.dart';
import 'package:aveli/features/studio/widgets/studio_collapsible_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const int kSpecialOfferProductTitleMaxLength = 96;
const int kSpecialOfferProductDescriptionMaxLength = 600;
const int kSpecialOfferProductTaglineMaxLength = 140;

final RegExp kSpecialOfferProductSurfaceForbiddenCharacters = RegExp(
  r'[\x00-\x1f\x7f-\x9f]',
);

class _SpecialOfferDependencyChallenge {
  const _SpecialOfferDependencyChallenge({
    required this.planHash,
    required this.offerLabels,
    required this.affectsActiveOffer,
  });

  final String planHash;
  final List<String> offerLabels;

  final bool affectsActiveOffer;

  static _SpecialOfferDependencyChallenge? fromError(Object error) {
    if (error is! DioException || error.response?.statusCode != 409) {
      return null;
    }
    final payload = _dependencyPayload(error.response?.data);
    if (payload == null ||
        _safeString(payload, 'error_code') !=
            'special_offer_course_dependency_confirmation_required') {
      return null;
    }
    final planHash = _safeString(payload, 'confirmation_plan_hash');
    if (planHash == null || planHash.length != 64) {
      return null;
    }
    final labels = <String>[];
    var affectsActiveOffer = false;
    final offers = payload['affected_offers'];
    if (offers is List) {
      for (final offer in offers) {
        if (offer is! Map) continue;
        labels.add(
          _safeString(offer, 'title') ??
              _safeString(offer, 'special_offer_id') ??
              'Specialerbjudande',
        );
        if (_safeString(offer, 'lifecycle_status')?.toLowerCase() == 'active') {
          affectsActiveOffer = true;
        }
      }
    }
    return _SpecialOfferDependencyChallenge(
      planHash: planHash,
      offerLabels: labels.toSet().toList(growable: false),
      affectsActiveOffer: affectsActiveOffer,
    );
  }

  static Map<dynamic, dynamic>? _dependencyPayload(Object? data) {
    if (data is! Map) {
      return null;
    }
    final detail = data['detail'];
    if (detail is Map) {
      return detail;
    }
    return data;
  }

  static String? _safeString(Map<dynamic, dynamic> source, Object key) {
    final value = source[key];
    if (value is String) {
      final trimmed = value.trim();
      return trimmed.isEmpty ? null : trimmed;
    }
    if (value == null) return null;
    final normalized = value.toString().trim();
    return normalized.isEmpty ? null : normalized;
  }
}

class _SpecialOfferDependencyCanceled implements Exception {
  const _SpecialOfferDependencyCanceled();
}

class SpecialOfferVideoPick {
  const SpecialOfferVideoPick({
    required this.name,
    required this.size,
    required this.mimeType,
    required this.data,
  });

  final String name;
  final int size;
  final String mimeType;
  final Object data;
}

typedef SpecialOfferVideoPicker = Future<SpecialOfferVideoPick?> Function();

String specialOfferVideoMimeType(String filename, String? reported) {
  final normalized = reported?.trim().toLowerCase() ?? '';
  if (normalized.startsWith('video/')) return normalized;
  final dot = filename.lastIndexOf('.');
  final extension = dot < 0 ? '' : filename.substring(dot + 1).toLowerCase();
  return switch (extension) {
    'mov' => 'video/quicktime',
    'm4v' => 'video/x-m4v',
    'webm' => 'video/webm',
    'mkv' => 'video/x-matroska',
    _ => 'video/mp4',
  };
}

Future<SpecialOfferVideoPick?> pickSpecialOfferVideo() async {
  if (kIsWeb) {
    final picked = await web_picker.pickFilesFromHtml(
      allowedExtensions: const ['mp4', 'mov', 'm4v', 'webm'],
      allowMultiple: false,
      accept: 'video/*',
    );
    if (picked == null || picked.isEmpty) return null;
    final file = picked.first;
    return SpecialOfferVideoPick(
      name: file.name,
      size: file.bytes.length,
      mimeType: specialOfferVideoMimeType(file.name, file.mimeType),
      data: file.bytes,
    );
  }
  final picked = await FilePicker.platform.pickFiles(
    type: FileType.video,
    withData: false,
    withReadStream: true,
    allowMultiple: false,
  );
  if (picked == null || picked.files.isEmpty) return null;
  final file = picked.files.first;
  final stream = file.readStream;
  if (stream == null) return null;
  return SpecialOfferVideoPick(
    name: file.name,
    size: file.size,
    mimeType: specialOfferVideoMimeType(file.name, null),
    data: stream,
  );
}

class TeacherHomeScreen extends ConsumerStatefulWidget {
  const TeacherHomeScreen({super.key, this.specialOfferVideoPicker});

  final SpecialOfferVideoPicker? specialOfferVideoPicker;

  @override
  ConsumerState<TeacherHomeScreen> createState() => _TeacherHomeScreenState();
}

class _TeacherHomeScreenState extends ConsumerState<TeacherHomeScreen> {
  static const _uuid = Uuid();
  static const _specialOfferGenerateImageSuccessMessage =
      'Bildgenereringen startade.';
  static const _specialOfferGenerateImageInactiveMessage =
      'Erbjudandet är inte längre aktivt. Aktivera erbjudandet innan du genererar bild.';
  static const _specialOfferGenerateImagePermissionMessage =
      'Du saknar behörighet att generera bild för erbjudandet.';
  static const _specialOfferGenerateImageReadinessMessage =
      'Erbjudandet saknar färdiga kursbilder eller är inte redo för bildgenerering.';
  static const _specialOfferGenerateImageProviderMessage =
      'Bilden kunde inte skapas just nu. Försök igen om en stund.';
  static const _specialOfferGenerateImageGenericMessage =
      'Kunde inte generera bild. Försök igen eller kontrollera erbjudandets status.';
  static const _specialOfferGenerateImageCheckingMessage =
      'Bildgenereringen tar längre tid än väntat. Vi kontrollerar om bilden blev klar innan du försöker igen.';
  static const _specialOfferGenerateImageUnknownMessage =
      'Vi kan ännu inte se om bilden blev klar. Vänta en stund och kontrollera igen innan du startar en ny generering.';
  static const _specialOfferImageAlreadyExistsMessage =
      'Erbjudandebilden är redan skapad. Använd Gör ny bild.';
  static const _specialOfferPackageDescriptionReadinessMessage =
      'Erbjudandet saknar rubrik eller kursunderlag för paketbeskrivning.';
  static const _specialOfferActivateSuccessMessage = 'Erbjudandet aktiverades.';
  static const _specialOfferActivateGenericMessage =
      'Kunde inte aktivera erbjudandet. Kontrollera erbjudandets status.';
  static const _specialOfferShareLinkSuccessMessage =
      'Erbjudandelänken kopierades.';
  static const _specialOfferShareLinkCopyFailedMessage =
      'Länken skapades men kunde inte kopieras.';
  static const _specialOfferShareLinkGenericMessage =
      'Kunde inte skapa erbjudandelänk. Kontrollera erbjudandets status.';

  static String _debugLifecycleValue(Object? value) {
    if (value == null) return 'null';
    final escaped = value
        .toString()
        .replaceAll('\\', r'\\')
        .replaceAll('\r', r'\r')
        .replaceAll('\n', r'\n')
        .replaceAll('\t', r'\t')
        .replaceAll(' ', '_');
    return escaped.isEmpty ? '<empty>' : escaped;
  }

  static void _logShareLinkAuthProbe(
    String event,
    Map<String, Object?> fields,
  ) {
    assert(() {
      final details = fields.entries
          .map((entry) => '${entry.key}=${_debugLifecycleValue(entry.value)}')
          .join(' ');
      debugPrint(
        '[AveliEditorLifecycle] event=share_link_auth.$event $details',
      );
      return true;
    }());
  }

  final Set<String> _deletingCourseIds = <String>{};
  final Set<String> _hiddenCourseIds = <String>{};
  final Set<String> _selectedInvitationCourseIds = <String>{};
  final Set<String> _selectedDirectAccessCourseIds = <String>{};
  final Set<String> _selectedDirectAccessFamilyIds = <String>{};
  final TextEditingController _invitationEmailCtrl = TextEditingController();
  final TextEditingController _invitationDurationCtrl = TextEditingController(
    text: '14',
  );
  final TextEditingController _directAccessEmailCtrl = TextEditingController();
  final TextEditingController _directAccessCustomDurationCtrl =
      TextEditingController();
  final TextEditingController _directAccessReasonCtrl = TextEditingController();
  final TextEditingController _directAccessNoteCtrl = TextEditingController();

  CampaignPanelController? _campaignController;

  String? _campaignControllerKey;
  bool _campaignSaving = false;
  bool _campaignPreviewInFlight = false;
  bool _campaignDiscardInFlight = false;
  bool _campaignOccurrenceBusy = false;
  bool _campaignGenerationInFlight = false;
  bool _campaignStartInFlight = false;
  bool _campaignCancelInFlight = false;
  String? _campaignGenerationMessage;
  String? _campaignOccurrenceLoadKey;
  String? _campaignPreviewSentTo;
  String? _campaignPreviewError;
  String? _cancelledCampaignHistoryKey;
  CampaignSchedule? _cancelledCampaignHistorySchedule;
  bool _cancelledCampaignHistoryLoading = false;
  static const List<int> _directAccessDurationPresets = <int>[30, 90, 180, 365];
  String _invitationDurationUnit = 'days';
  bool _grantMembership = true;
  bool _grantCourses = false;
  bool _sendingInvitation = false;
  bool _directAccessGrantMembership = false;
  bool _sendingDirectAccessGrant = false;
  int _directAccessDurationPresetDays = 30;
  String? _invitationSuccessMessage;
  DirectAccessGrantResponse? _directAccessSuccess;
  String? _specialOfferAction;
  bool _specialOfferExpanded = false;
  double? _specialOfferVideoProgress;
  String? _specialOfferVideoMessage;
  Timer? _specialOfferVideoPollTimer;
  static const Duration _specialOfferVideoPollInterval = Duration(seconds: 5);

  @override
  void dispose() {
    _invitationEmailCtrl.dispose();
    _invitationDurationCtrl.dispose();
    _directAccessEmailCtrl.dispose();
    _directAccessCustomDurationCtrl.dispose();
    _directAccessReasonCtrl.dispose();
    _directAccessNoteCtrl.dispose();
    _campaignController?.dispose();
    _specialOfferVideoPollTimer?.cancel();
    super.dispose();
  }

  void _setInvitationCourseSelected(String courseId, bool selected) {
    final normalizedCourseId = courseId.trim();
    if (normalizedCourseId.isEmpty) return;
    setState(() {
      if (selected) {
        _selectedInvitationCourseIds.add(normalizedCourseId);
      } else {
        _selectedInvitationCourseIds.remove(normalizedCourseId);
      }
    });
  }

  void _setDirectAccessCourseSelected(String courseId, bool selected) {
    final normalizedCourseId = courseId.trim();
    if (normalizedCourseId.isEmpty) return;
    setState(() {
      if (selected) {
        _selectedDirectAccessCourseIds.add(normalizedCourseId);
      } else {
        _selectedDirectAccessCourseIds.remove(normalizedCourseId);
      }
    });
  }

  void _setDirectAccessFamilySelected(String familyId, bool selected) {
    final normalizedFamilyId = familyId.trim();
    if (normalizedFamilyId.isEmpty) return;
    setState(() {
      if (selected) {
        _selectedDirectAccessFamilyIds.add(normalizedFamilyId);
      } else {
        _selectedDirectAccessFamilyIds.remove(normalizedFamilyId);
      }
    });
  }

  List<CourseStudio> _purchaseCourseGrantCandidates(
    List<CourseStudio> courses,
  ) {
    return courses
        .where((course) => course.requiredEnrollmentSource == 'purchase')
        .toList(growable: false);
  }

  List<CourseStudio> _invitationCourseGrantCandidates(
    List<CourseStudio> courses,
  ) {
    return _purchaseCourseGrantCandidates(courses);
  }

  Future<void> _confirmAndDeleteCourse(
    BuildContext context,
    CourseStudio course,
  ) async {
    final courseId = course.id.trim();
    if (courseId.isEmpty) return;

    final title = course.title.trim();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Ta bort kurs'),
        content: Text(
          title.isEmpty
              ? 'Vill du ta bort kursen? Detta går inte att ångra.'
              : 'Vill du ta bort "$title"? Detta går inte att ångra.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Avbryt'),
          ),
          FilledButton.icon(
            onPressed: () => Navigator.of(context).pop(true),
            icon: const Icon(Icons.delete_outline),
            label: const Text('Ta bort'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    setState(() {
      _deletingCourseIds.add(courseId);
      _hiddenCourseIds.add(courseId);
    });

    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.deleteCourse(courseId);
      ref
          .read(teacherCourseFamilyOperationalIndexFreshnessProvider)
          .markStale(
            TeacherCourseFamilyOperationalIndexFreshnessCause
                .courseMembershipChanged,
          );
      if (!mounted) return;
      setState(() => _deletingCourseIds.remove(courseId));
      ref.invalidate(myCoursesProvider);
      ref.invalidate(studioCoursesProvider);
      if (!context.mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Kurs borttagen.')));
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _deletingCourseIds.remove(courseId);
        _hiddenCourseIds.remove(courseId);
      });
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Kunde inte ta bort kursen.')),
      );
    }
  }

  Future<void> _sendInvitation(
    BuildContext context, {
    required List<CourseStudio> courses,
  }) async {
    final email = _invitationEmailCtrl.text.trim();
    if (_invitationSuccessMessage != null) {
      setState(() => _invitationSuccessMessage = null);
    }
    if (!_isValidEmail(email)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Ange en giltig e-postadress.')),
      );
      return;
    }

    if (!_grantMembership && !_grantCourses) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Du måste välja minst en tillgång')),
      );
      return;
    }

    int? freeDays;
    int? freeMonths;
    if (_grantMembership) {
      final durationValue = int.tryParse(_invitationDurationCtrl.text.trim());
      if (durationValue == null || durationValue <= 0) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Ange en giltig längd för inbjudan.')),
        );
        return;
      }
      freeDays = _invitationDurationUnit == 'days' ? durationValue : null;
      freeMonths = _invitationDurationUnit == 'months' ? durationValue : null;
    }

    final grantCandidateIds = _invitationCourseGrantCandidates(
      courses,
    ).map((course) => course.id.trim()).where((id) => id.isNotEmpty).toSet();
    final selectedCourseIds = _grantCourses
        ? _selectedInvitationCourseIds
              .where(grantCandidateIds.contains)
              .toList(growable: false)
        : const <String>[];
    if (_grantCourses && selectedCourseIds.isEmpty) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Välj minst en kurs.')));
      return;
    }

    if (selectedCourseIds.isEmpty && freeDays == null && freeMonths == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Du måste välja minst en tillgång')),
      );
      return;
    }

    setState(() => _sendingInvitation = true);
    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.createInvitation(
        email: email,
        courseIds: selectedCourseIds,
        freeDays: freeDays,
        freeMonths: freeMonths,
      );
      if (!mounted || !context.mounted) return;
      setState(() {
        _invitationEmailCtrl.clear();
        _invitationDurationCtrl.text = '14';
        _invitationDurationUnit = 'days';
        _grantMembership = true;
        _grantCourses = false;
        _selectedInvitationCourseIds.clear();
        _invitationSuccessMessage = 'Inbjudan skickad till $email';
      });
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('Inbjudan skickad till $email')));
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_invitationSubmissionErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        setState(() => _sendingInvitation = false);
      }
    }
  }

  int? _directAccessMembershipDurationDays() {
    if (!_directAccessGrantMembership) {
      return null;
    }
    final customText = _directAccessCustomDurationCtrl.text.trim();
    if (customText.isNotEmpty) {
      final customDays = int.tryParse(customText);
      if (customDays == null || customDays <= 0) {
        return null;
      }
      return customDays;
    }
    return _directAccessDurationPresetDays;
  }

  bool get _directAccessHasGrantIntent {
    return _directAccessGrantMembership ||
        _selectedDirectAccessCourseIds.isNotEmpty ||
        _selectedDirectAccessFamilyIds.isNotEmpty;
  }

  bool get _directAccessCanSubmit {
    return !_sendingDirectAccessGrant &&
        _isValidEmail(_directAccessEmailCtrl.text.trim()) &&
        _directAccessReasonCtrl.text.trim().isNotEmpty &&
        _directAccessHasGrantIntent &&
        (!_directAccessGrantMembership ||
            _directAccessMembershipDurationDays() != null);
  }

  Listenable get _directAccessSubmitListenable => Listenable.merge([
    _directAccessEmailCtrl,
    _directAccessReasonCtrl,
    _directAccessCustomDurationCtrl,
  ]);

  Set<String> _directAccessEligibleFamilyIds({
    required List<CourseFamilyStudio> families,
    required List<CourseStudio> courses,
  }) {
    final eligibleFamilyIds = <String>{};
    for (final family in families) {
      final familyId = family.id.trim();
      if (familyId.isEmpty) continue;
      final familyCourses = courses
          .where((course) => course.courseGroupId.trim() == familyId)
          .toList(growable: false);
      if (familyCourses.isEmpty) continue;
      final purchaseCourses = _purchaseCourseGrantCandidates(familyCourses);
      if (purchaseCourses.length == familyCourses.length) {
        eligibleFamilyIds.add(familyId);
      }
    }
    return eligibleFamilyIds;
  }

  Future<void> _submitDirectAccessGrant(
    BuildContext context, {
    required List<CourseStudio> courses,
    required List<CourseFamilyStudio> families,
  }) async {
    final email = _directAccessEmailCtrl.text.trim();
    final reason = _directAccessReasonCtrl.text.trim();
    final noteText = _directAccessNoteCtrl.text.trim();
    final note = noteText.isEmpty ? null : noteText;
    final membershipDurationDays = _directAccessMembershipDurationDays();

    if (!_isValidEmail(email)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Ange en giltig e-postadress.')),
      );
      return;
    }
    if (reason.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Ange en orsak till tillgången.')),
      );
      return;
    }
    if (_directAccessGrantMembership && membershipDurationDays == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Ange ett giltigt antal dagar.')),
      );
      return;
    }

    final eligibleCourseIds = _purchaseCourseGrantCandidates(
      courses,
    ).map((course) => course.id.trim()).where((id) => id.isNotEmpty).toSet();
    final eligibleFamilyIds = _directAccessEligibleFamilyIds(
      families: families,
      courses: courses,
    );
    final selectedCourseIds =
        _selectedDirectAccessCourseIds
            .where(eligibleCourseIds.contains)
            .toList(growable: false)
          ..sort();
    final selectedFamilyIds =
        _selectedDirectAccessFamilyIds
            .where(eligibleFamilyIds.contains)
            .toList(growable: false)
          ..sort();

    if (!_directAccessGrantMembership &&
        selectedCourseIds.isEmpty &&
        selectedFamilyIds.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Välj medlemskap eller minst en tillgång.'),
        ),
      );
      return;
    }

    final selectedCourseNames = courses
        .where((course) => selectedCourseIds.contains(course.id.trim()))
        .map((course) => course.title)
        .toList(growable: false);
    final selectedFamilyNames = families
        .where((family) => selectedFamilyIds.contains(family.id.trim()))
        .map((family) => family.name)
        .toList(growable: false);

    final confirmed = await _showDirectAccessGrantConfirmation(
      context,
      email: email,
      courseNames: selectedCourseNames,
      familyNames: selectedFamilyNames,
      membershipDurationDays: membershipDurationDays,
      reason: reason,
    );
    if (confirmed != true) {
      return;
    }

    setState(() {
      _sendingDirectAccessGrant = true;
      _directAccessSuccess = null;
    });
    try {
      final repo = ref.read(studioRepositoryProvider);
      final response = await repo.createDirectAccessGrant(
        DirectAccessGrantRequest(
          clientRequestId: _uuid.v4(),
          email: email,
          courseIds: selectedCourseIds,
          courseFamilyIds: selectedFamilyIds,
          membershipDurationDays: membershipDurationDays,
          reason: reason,
          note: note,
        ),
      );
      if (!mounted || !context.mounted) return;
      setState(() {
        _selectedDirectAccessCourseIds.clear();
        _selectedDirectAccessFamilyIds.clear();
        _directAccessEmailCtrl.clear();
        _directAccessCustomDurationCtrl.clear();
        _directAccessReasonCtrl.clear();
        _directAccessNoteCtrl.clear();
        _directAccessGrantMembership = false;
        _directAccessDurationPresetDays = 30;
        _directAccessSuccess = response;
      });
      final message = response.isIdempotentReplay
          ? 'Samma begäran har redan behandlats. Ingen dubbel tillgång skapades.'
          : 'Tillgången har lagts till.';
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_directAccessSubmissionErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        setState(() => _sendingDirectAccessGrant = false);
      }
    }
  }

  Future<bool?> _showDirectAccessGrantConfirmation(
    BuildContext context, {
    required String email,
    required List<String> courseNames,
    required List<String> familyNames,
    required int? membershipDurationDays,
    required String reason,
  }) {
    final summaryRows = <Widget>[
      _DirectAccessConfirmationRow(label: 'Medlem', value: email),
      _DirectAccessConfirmationRow(
        label: 'Medlemskap',
        value: membershipDurationDays == null
            ? 'Inget medlemskap'
            : '$membershipDurationDays dagar',
      ),
      _DirectAccessConfirmationRow(
        label: 'Kursfamiljer',
        value: familyNames.isEmpty ? 'Inga' : familyNames.join(', '),
      ),
      _DirectAccessConfirmationRow(
        label: 'Kurser',
        value: courseNames.isEmpty ? 'Inga' : courseNames.join(', '),
      ),
      _DirectAccessConfirmationRow(label: 'Orsak', value: reason),
    ];

    return showDialog<bool>(
      context: context,
      builder: (dialogContext) {
        return AlertDialog(
          title: const Text('Bekräfta tillgång'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Tillgången ges direkt till medlemmen. Ingen inbjudan eller e-post skickas.',
                ),
                const SizedBox(height: 16),
                ...summaryRows,
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: const Text('Avbryt'),
            ),
            FilledButton.icon(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              icon: const Icon(Icons.check_circle_outline),
              label: const Text('Ge tillgång'),
            ),
          ],
        );
      },
    );
  }

  Future<T> _runWithSpecialOfferDependencyConfirmation<T>(
    Future<T> Function({String? confirmationHash}) operation,
  ) async {
    try {
      return await operation();
    } on DioException catch (error) {
      final challenge = _SpecialOfferDependencyChallenge.fromError(error);
      if (challenge == null) {
        rethrow;
      }
      final confirmationHash = await _showSpecialOfferDependencyConfirmation(
        challenge,
      );
      if (confirmationHash == null) {
        throw const _SpecialOfferDependencyCanceled();
      }
      return operation(confirmationHash: confirmationHash);
    }
  }

  Future<String?> _showSpecialOfferDependencyConfirmation(
    _SpecialOfferDependencyChallenge challenge,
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
        key: const ValueKey('special-offer-edit-confirmation'),
        title: Text(
          challenge.affectsActiveOffer
              ? 'Erbjudandet slutar gå att köpa'
              : 'Paketbeskrivning påverkas',
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (challenge.affectsActiveOffer) ...[
              const Text(
                'Erbjudandet är aktivt och går att köpa just nu. Sparar du '
                'ändringen slutar det gå att köpa direkt.',
              ),
              const SizedBox(height: 12),
              const Text(
                'Under tiden ser dina elever Avelis ordinarie erbjudande i '
                'familjen i stället för ditt. De blir inte utan något — de '
                'får inte ditt.',
              ),
              const SizedBox(height: 12),
              const Text(
                'Så tar du tillbaka det: gör en ny paketbeskrivning om du '
                'ändrat rubrik, kurser eller pris, och tryck sedan '
                '"Förbered erbjudande". Erbjudandet förblir aktivt hela '
                'tiden och behöver inte aktiveras om.',
              ),
            ] else ...[
              const Text(
                'Det här erbjudandet har en aktuell paketbeskrivning.',
              ),
              const SizedBox(height: 12),
              const Text(
                'Innehållet har ändrats sedan det genererades. Du kan '
                'generera om det om du vill.',
              ),
            ],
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

  String? _specialOfferForbiddenCharacterMessage({
    required String productTitle,
    required String productDescription,
    required String productTagline,
  }) {
    for (final field in <(String, String)>[
      ('Rubriken', productTitle),
      ('Beskrivningen', productDescription),
      ('Kort budskap', productTagline),
    ]) {
      if (kSpecialOfferProductSurfaceForbiddenCharacters.hasMatch(field.$2)) {
        return '${field.$1} kan inte innehålla radbrytningar eller '
            'styrtecken. Skriv texten i ett stycke och spara igen.';
      }
    }
    return null;
  }

  Future<_SpecialOfferDraft?> _showSpecialOfferDialog(
    BuildContext context, {
    required List<CourseStudio> courses,
    SpecialOfferExecutionState? initialOffer,
  }) {
    final productTitleController = TextEditingController(
      text: initialOffer?.productTitle ?? '',
    );
    final productDescriptionController = TextEditingController(
      text: initialOffer?.productDescription ?? '',
    );
    final productTaglineController = TextEditingController(
      text: initialOffer?.productTagline ?? '',
    );
    final priceController = TextEditingController(
      text: initialOffer == null
          ? ''
          : (initialOffer.priceAmountCents ~/ 100).toString(),
    );
    final selectedCourseIds = <String>{...?initialOffer?.courseIds};
    String? validationMessage;
    int? educationMonths = initialOffer?.educationFacts?.months;
    final requiresEducationLength =
        initialOffer == null || initialOffer.educationFacts != null;
    final canEditEducationLength =
        initialOffer == null ||
        (initialOffer.lifecycleStatus == 'draft' && requiresEducationLength);
    EducationOfferPreview? preview;
    String? previewInputKey;
    bool previewBusy = false;
    String inputKey() =>
        '${(selectedCourseIds.toList()..sort()).join(',')}|${priceController.text.trim()}|$educationMonths';

    final route = DialogRoute<_SpecialOfferDraft>(
      context: context,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            final previewPrice = int.tryParse(
              priceController.text.replaceAll(' ', '').trim(),
            );
            final previewCurrent =
                preview != null && previewInputKey == inputKey();
            final canPreview =
                selectedCourseIds.isNotEmpty &&
                previewPrice != null &&
                previewPrice > 0 &&
                (!requiresEducationLength || educationMonths != null);

            return AlertDialog(
              title: Text(
                initialOffer == null
                    ? 'Skapa erbjudande'
                    : 'Redigera erbjudande',
              ),
              content: SizedBox(
                width: 520,
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      TextField(
                        controller: productTitleController,
                        maxLength: kSpecialOfferProductTitleMaxLength,
                        decoration: const InputDecoration(labelText: 'Rubrik'),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: productDescriptionController,
                        minLines: 2,
                        maxLines: 4,
                        maxLength: kSpecialOfferProductDescriptionMaxLength,
                        decoration: const InputDecoration(
                          labelText: 'Beskrivning',
                          alignLabelWithHint: true,
                        ),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: productTaglineController,
                        maxLength: kSpecialOfferProductTaglineMaxLength,
                        decoration: const InputDecoration(
                          labelText: 'Kort budskap (valfritt)',
                        ),
                      ),
                      const SizedBox(height: 16),
                      if (requiresEducationLength) ...[
                        DropdownButtonFormField<int>(
                          isExpanded: true,
                          key: const ValueKey('education-duration-selector'),
                          initialValue: educationMonths,
                          decoration: const InputDecoration(
                            labelText: 'Utbildningens längd',
                          ),
                          items: const [
                            DropdownMenuItem(
                              value: 12,
                              child: Text('12 månader – ettårig utbildning'),
                            ),
                            DropdownMenuItem(
                              value: 9,
                              child: Text('9 månader'),
                            ),
                          ],
                          onChanged: canEditEducationLength
                              ? (value) => setDialogState(
                                  () => educationMonths = value,
                                )
                              : null,
                        ),
                        const SizedBox(height: 8),
                        const Text(
                          'Medlemskap ingår under hela utbildningsperioden.',
                        ),
                        const SizedBox(height: 16),
                      ],
                      TextField(
                        controller: priceController,
                        onChanged: (_) => setDialogState(() {}),
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          labelText: 'Pris (kr)',
                          prefixText: 'kr ',
                        ),
                      ),
                      const SizedBox(height: 16),
                      OutlinedButton.icon(
                        key: const ValueKey('education-refresh-preview'),
                        icon: previewBusy
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : const Icon(Icons.preview),
                        label: const Text('Förhandsvisa pris och villkor'),
                        onPressed: !canPreview || previewBusy
                            ? null
                            : () async {
                                final requestedKey = inputKey();
                                setDialogState(() => previewBusy = true);
                                try {
                                  final value = await ref
                                      .read(studioRepositoryProvider)
                                      .previewEducationOffer(
                                        courseIds: courses
                                            .where(
                                              (c) => selectedCourseIds.contains(
                                                c.id,
                                              ),
                                            )
                                            .map((c) => c.id)
                                            .toList(),
                                        priceAmountCents: previewPrice * 100,
                                        educationDurationMonths:
                                            educationMonths,
                                      );
                                  if (!dialogContext.mounted) return;
                                  setDialogState(() {
                                    preview = value;
                                    previewInputKey = requestedKey;
                                    validationMessage = null;
                                  });
                                } catch (_) {
                                  if (dialogContext.mounted) {
                                    setDialogState(
                                      () => validationMessage =
                                          'Förhandsvisningen kunde inte hämtas. Försök igen.',
                                    );
                                  }
                                } finally {
                                  if (dialogContext.mounted) {
                                    setDialogState(() => previewBusy = false);
                                  }
                                }
                              },
                      ),
                      if (previewCurrent) ...[
                        Text(
                          preview!.priceText,
                          key: const ValueKey(
                            'special-offer-price-comparison-preview',
                          ),
                        ),
                        if (preview!.comparisonText != null)
                          Text(preview!.comparisonText!),
                        if (preview!.facts case final facts?) ...[
                          const SizedBox(height: 8),
                          Text(facts.educationText),
                          Text(facts.existingMemberText),
                          Text(facts.newMemberText),
                        ],
                      ] else
                        const Text(
                          'Välj kurser, pris och utbildningslängd och förhandsvisa innan du sparar.',
                        ),
                      const SizedBox(height: 6),
                      const Text(
                        'Paketpris och jämförelse visas automatiskt i erbjudandet och kampanjmejlet. '
                        'Skriv därför inga belopp i rubriken eller mejltexten. '
                        'Jämförelsen utgår från kursernas aktuella priser. För ett '
                        'utbildningspaket räknas också de ingående medlemsmånaderna in, till månadspris.',
                      ),
                      const SizedBox(height: 16),
                      Text(
                        'Välj kurser',
                        style: Theme.of(context).textTheme.titleMedium
                            ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 8),
                      for (final course in courses)
                        CheckboxListTile(
                          contentPadding: EdgeInsets.zero,
                          value: selectedCourseIds.contains(course.id),
                          onChanged: (selected) {
                            setDialogState(() {
                              if (selected == true) {
                                if (selectedCourseIds.length < 5) {
                                  selectedCourseIds.add(course.id);
                                }
                              } else {
                                selectedCourseIds.remove(course.id);
                              }
                              validationMessage = null;
                            });
                          },
                          title: Text(course.title),
                          subtitle: Text(_coursePositionLabel(course)),
                        ),
                      if (validationMessage != null) ...[
                        const SizedBox(height: 8),
                        Text(
                          validationMessage!,
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(
                                color: Theme.of(context).colorScheme.error,
                              ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.of(dialogContext).pop(),
                  child: const Text('Avbryt'),
                ),
                FilledButton(
                  onPressed: !previewCurrent || previewBusy
                      ? null
                      : () {
                          final forbiddenCharacterMessage =
                              _specialOfferForbiddenCharacterMessage(
                                productTitle: productTitleController.text,
                                productDescription:
                                    productDescriptionController.text,
                                productTagline: productTaglineController.text,
                              );
                          if (forbiddenCharacterMessage != null) {
                            setDialogState(() {
                              validationMessage = forbiddenCharacterMessage;
                            });
                            return;
                          }
                          final priceKronor = int.tryParse(
                            priceController.text.replaceAll(' ', '').trim(),
                          );
                          if (priceKronor == null || priceKronor <= 0) {
                            setDialogState(() {
                              validationMessage = 'Ange ett giltigt pris.';
                            });
                            return;
                          }
                          if (selectedCourseIds.isEmpty ||
                              selectedCourseIds.length > 5) {
                            setDialogState(() {
                              validationMessage = 'Välj mellan 1 och 5 kurser.';
                            });
                            return;
                          }
                          final orderedCourseIds = courses
                              .where(
                                (course) =>
                                    selectedCourseIds.contains(course.id),
                              )
                              .map((course) => course.id)
                              .toList(growable: false);
                          Navigator.of(dialogContext).pop(
                            _SpecialOfferDraft(
                              productTitle: productTitleController.text,
                              productDescription:
                                  productDescriptionController.text,
                              productTagline: productTaglineController.text,
                              priceAmountCents: priceKronor * 100,
                              courseIds: orderedCourseIds,
                              educationDurationMonths: educationMonths,
                            ),
                          );
                        },
                  child: Text(
                    initialOffer == null
                        ? 'Skapa erbjudande'
                        : 'Spara erbjudande',
                  ),
                ),
              ],
            );
          },
        );
      },
    );
    final result = Navigator.of(context, rootNavigator: true).push(route);
    unawaited(
      route.completed.whenComplete(() {
        productTitleController.dispose();
        productDescriptionController.dispose();
        productTaglineController.dispose();
        priceController.dispose();
      }),
    );
    return result;
  }

  Future<void> _editSpecialOffer(
    BuildContext context, {
    required List<CourseStudio> courses,
    SpecialOfferExecutionState? currentOffer,
  }) async {
    final messenger = ScaffoldMessenger.of(context);
    if (courses.isEmpty) {
      messenger.showSnackBar(
        const SnackBar(
          content: Text(
            'Du behöver minst en kurs för att skapa ett erbjudande.',
          ),
        ),
      );
      return;
    }

    final draft = await _showSpecialOfferDialog(
      context,
      courses: courses,
      initialOffer: currentOffer,
    );
    if (draft == null) return;

    setState(() => _specialOfferAction = 'save');
    try {
      final repo = ref.read(studioRepositoryProvider);
      if (currentOffer == null) {
        await repo.createSpecialOfferExecution(
          courseIds: draft.courseIds,
          priceAmountCents: draft.priceAmountCents,
          productTitle: draft.productTitle,
          productDescription: draft.productDescription,
          productTagline: draft.productTagline,
          educationDurationMonths: draft.educationDurationMonths,
        );
      } else {
        await _runWithSpecialOfferDependencyConfirmation<void>(
          ({confirmationHash}) => repo.updateSpecialOfferExecution(
            currentOffer.specialOfferId,
            courseIds: draft.courseIds,
            priceAmountCents: draft.priceAmountCents,
            productTitle: draft.productTitle,
            productDescription: draft.productDescription,
            productTagline: draft.productTagline,
            educationDurationMonths:
                currentOffer.educationFacts?.months !=
                    draft.educationDurationMonths
                ? draft.educationDurationMonths
                : null,
            specialOfferDependencyConfirmationHash: confirmationHash,
          ),
        );
      }
    } on _SpecialOfferDependencyCanceled {
      return;
    } catch (error) {
      if (mounted) {
        messenger.showSnackBar(
          SnackBar(
            duration: const Duration(seconds: 8),
            content: Text(
              _specialOfferSaveErrorMessage(
                error,
                wasUpdate: currentOffer != null,
              ),
            ),
          ),
        );
      }
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  String _specialOfferSaveErrorMessage(
    Object error, {
    required bool wasUpdate,
  }) {
    final unchanged = wasUpdate
        ? 'Erbjudandet är oförändrat.'
        : 'Erbjudandet skapades inte.';
    final statusCode = _backendStatusCode(error);

    switch (_backendErrorCode(error)) {
      case 'special_offer_invalid_product_title':
        return 'Rubriken godtogs inte. Skriv högst '
            '$kSpecialOfferProductTitleMaxLength tecken, utan radbrytningar. '
            '$unchanged';
      case 'special_offer_invalid_product_description':
        return 'Beskrivningen godtogs inte. Skriv högst '
            '$kSpecialOfferProductDescriptionMaxLength tecken i ett stycke, '
            'utan radbrytningar. $unchanged';
      case 'special_offer_invalid_product_tagline':
        return 'Kort budskap godtogs inte. Skriv högst '
            '$kSpecialOfferProductTaglineMaxLength tecken, utan '
            'radbrytningar. $unchanged';
      case 'special_offer_product_description_moderation_rejected':
        return 'Beskrivningen stoppades i granskningen och sparades inte. '
            'Skriv om den och spara igen.';

      case 'special_offer_invalid_price_amount':
        return 'Priset godtogs inte. Ange ett helt antal kronor större än '
            'noll. $unchanged';
      case 'special_offer_invalid_price_currency':
        return 'Valutan godtogs inte. Erbjudanden säljs i kronor. $unchanged';

      case 'special_offer_invalid_course_count':
        return 'Välj mellan 1 och 5 kurser. $unchanged';
      case 'special_offer_duplicate_courses':
        return 'Samma kurs är vald flera gånger. Välj varje kurs en gång. '
            '$unchanged';
      case 'special_offer_invalid_course_id':
      case 'special_offer_invalid_course_ids':
        return 'En vald kurs kunde inte läsas. Öppna rutan igen och välj '
            'kurserna på nytt. $unchanged';
      case 'special_offer_course_not_found':
        return 'En av kurserna finns inte längre. Öppna rutan igen och välj '
            'om kurserna. $unchanged';
      case 'special_offer_course_teacher_mismatch':
        return 'En vald kurs hör till en annan lärare. Välj bara dina egna '
            'kurser. $unchanged';

      case 'offer_not_owned':
      case 'special_offer_not_owned':
        return 'Erbjudandet hör till en annan lärare och kan inte ändras '
            'härifrån.';
      case 'offer_not_found':
      case 'special_offer_not_found':
        return 'Erbjudandet finns inte längre. Ladda om sidan så ser du det '
            'som gäller nu.';
      case 'offer_not_active':
      case 'special_offer_archived':
        return 'Erbjudandet är arkiverat och går inte att ändra. Skapa ett '
            'nytt i stället.';
      case 'special_offer_state_conflict':
        return 'Erbjudandet ändrades någon annanstans medan rutan var öppen. '
            'Öppna Redigera erbjudande igen så ser du det som gäller — '
            'ingenting av det du skrev sparades.';

      case 'special_offer_domain_constraint_violation':
        return 'Uppgifterna godtogs inte. Kontrollera rubrik (max '
            '$kSpecialOfferProductTitleMaxLength tecken), beskrivning (max '
            '$kSpecialOfferProductDescriptionMaxLength), kort budskap (max '
            '$kSpecialOfferProductTaglineMaxLength), pris och valda kurser. '
            '$unchanged';
      case 'special_offer_package_description_invalidation_failed':
      case 'special_offer_domain_persistence_failed':
      case 'special_offer_domain_unavailable':
        return 'Erbjudandet kunde inte sparas just nu. $unchanged Försök '
            'igen om en stund.';
    }

    if (statusCode == 401 || statusCode == 403) {
      return 'Du saknar behörighet att spara det här erbjudandet.';
    }
    if (statusCode == 404) {
      return 'Erbjudandet finns inte längre. Ladda om sidan så ser du det '
          'som gäller nu.';
    }
    if (statusCode != null && statusCode >= 500) {
      return 'Erbjudandet kunde inte sparas just nu. $unchanged Försök igen '
          'om en stund.';
    }
    if (statusCode != null && statusCode >= 400) {
      return 'Erbjudandet sparades inte. Kontrollera rubrik (max '
          '$kSpecialOfferProductTitleMaxLength tecken), beskrivning (max '
          '$kSpecialOfferProductDescriptionMaxLength), kort budskap (max '
          '$kSpecialOfferProductTaglineMaxLength), pris och valda kurser.';
    }
    return 'Erbjudandet kunde inte sparas — servern svarade inte. $unchanged '
        'Kontrollera uppkopplingen och försök igen.';
  }

  String _campaignErrorMessage(Object error, {required bool wasUpdate}) {
    return switch (campaignErrorCode(error)) {
      'campaign_already_live' =>
        'Erbjudandet har redan en kampanj. Stäng och öppna erbjudandet igen '
            'så visas den, och då kan du ändra den i stället.',
      'campaign_not_draft' =>
        'Kampanjen har redan skickats och går inte att ändra. Medlemmarna '
            'har fått brevet med det pris och den sluttid som stod i det.',
      'campaign_not_found' =>
        'Kampanjen finns inte längre. Öppna erbjudandet igen så visas det '
            'som gäller nu.',
      'campaign_not_owned' ||
      'special_offer_not_owned' => 'Kampanjen hör till en annan lärare.',
      'special_offer_archived' =>
        'Erbjudandet är arkiverat. Skapa och aktivera ett eget erbjudande för en ny kampanj.',
      'campaign_offer_not_active' =>
        'Erbjudandet är inte aktivt. Aktivera det innan du gör en kampanj.',
      'campaign_offer_title_missing' =>
        'Erbjudandet saknar rubrik. Spara en rubrik i Redigera erbjudande.',
      'campaign_offer_image_missing_or_invalid' =>
        'Erbjudandet behöver en användbar bild. Lägg till eller välj en bild.',
      'campaign_offer_package_description_missing_or_invalid' =>
        'Erbjudandet behöver en paketbeskrivning. Skriv, välj eller '
            'generera en.',
      'campaign_offer_commerce_stale' =>
        'Pris, valuta eller kursinnehåll har ändrats. Tryck på Förbered '
            'erbjudande för att synkronisera betalningen.',
      'campaign_offer_image_not_current' =>
        'Erbjudandebilden är inte aktuell längre. Tryck Förbered erbjudande '
            'så görs den om, och gör sedan kampanjen.',
      'campaign_offer_package_description_not_current' =>
        'Paketbeskrivningen är inte aktuell längre. Öppna Redigera '
            'paketbeskrivning och uppdatera texten innan du gör kampanjen.',
      'campaign_offer_not_prepared' =>
        'Erbjudandet är inte förberett. Tryck Förbered erbjudande.',
      'campaign_offer_payment_not_ready' =>
        'Betalningen är inte klar för erbjudandet. Tryck Förbered '
            'erbjudande.',
      'campaign_offer_not_sellable' =>
        'Erbjudandet går inte att köpa just nu. Tryck Förbered erbjudande.',
      'campaign_window_ends_before_start' =>
        'Kampanjens slut måste ligga efter starten.',
      'campaign_window_already_elapsed' =>
        'Kampanjens sluttid har redan passerat. Välj ett nytt slutdatum.',
      'campaign_window_too_short' =>
        'Kampanjen är för kort. Den måste vara minst en timme lång.',
      'campaign_window_too_long' =>
        'Kampanjen är för lång. Den kan som mest vara ett år.',
      'campaign_audience_kind_unsupported' =>
        'Målgruppen känns inte igen. Välj alla aktiva elever, alla medlemmar eller dina elever.',
      'campaign_preview_unavailable' => campaignPreviewErrorMessage(
        'campaign_preview_unavailable',
        draftWasSaved: true,
      ),
      'campaign_preview_send_failed' => campaignPreviewErrorMessage(
        'campaign_preview_send_failed',
        draftWasSaved: true,
      ),
      _ =>
        wasUpdate
            ? 'Kampanjen kunde inte ändras. Erbjudandet är sparat och '
                  'kampanjen är oförändrad.'
            : 'Erbjudandet sparades, men kampanjen kunde inte skapas.',
    };
  }

  String _campaignDiscardErrorMessage(Object error) {
    return switch (campaignErrorCode(error)) {
      'campaign_discard_not_draft' =>
        'Utkastet kan inte kastas eftersom kampanjen inte längre är ett '
            'oskickat utkast. Ladda om kampanjen.',
      'campaign_discard_member_delivery_recorded' =>
        'Utkastet kan inte kastas eftersom en medlemsleverans redan har '
            'registrerats.',
      'campaign_discard_eligibility_unavailable' =>
        'Utkastet kunde inte kastas eftersom medlemsleveranserna inte kunde '
            'kontrolleras säkert. Ingen ändring gjordes.',
      'campaign_discard_conflict' =>
        'Kampanjen ändrades samtidigt och utkastet kastades inte. Ladda om '
            'kampanjen.',
      'campaign_not_found' =>
        'Kampanjen finns inte längre. Ladda om erbjudandet.',
      'campaign_not_owned' => 'Kampanjen hör till en annan lärare.',
      _ => 'Utkastet kunde inte kastas. Ingen ändring gjordes.',
    };
  }

  String _campaignCancelErrorMessage(Object error) {
    return switch (campaignErrorCode(error)) {
      'campaign_cancel_not_sending' =>
        'Kampanjen är inte längre aktiv och kunde därför inte avbrytas. '
            'Ladda om kampanjen.',
      'campaign_cancel_window_elapsed' =>
        'Kampanjens sluttid har passerat. Avbrytningen genomfördes inte; '
            'kampanjens vanliga avslut gäller nu.',
      'campaign_cancellation_delivery_indeterminate' =>
        'Kampanjen kunde inte avbrytas säkert eftersom ett brev kan vara hos '
            'e-postleverantören utan slutligt svar. Kampanjen är fortfarande '
            'aktiv. Kontakta support innan du försöker igen.',
      'campaign_not_found' =>
        'Kampanjen finns inte längre. Ladda om erbjudandet.',
      'campaign_not_owned' => 'Kampanjen hör till en annan lärare.',
      _ =>
        'Kampanjen kunde inte avbrytas säkert. Den är fortfarande aktiv och '
            'inga nya löften visas i appen.',
    };
  }

  Future<OfferCampaign?> _persistCampaignDraft({
    required String specialOfferId,
    required CampaignDraft draft,
    String? existingCampaignId,
  }) {
    final repo = ref.read(offerCampaignRepositoryProvider);
    if (existingCampaignId != null) {
      return repo.updateCampaign(
        campaignId: existingCampaignId,
        startsAt: draft.startsAt,
        endsAt: draft.endsAt,
        audienceKind: draft.audienceKind,
        letter: draft.letter,
      );
    }
    return repo.createCampaign(
      specialOfferId: specialOfferId,
      startsAt: draft.startsAt,
      endsAt: draft.endsAt,
      audienceKind: draft.audienceKind,
      letter: draft.letter,
      contentSourceKind: draft.contentSourceKind,
    );
  }

  Future<void> _saveAndOfferToSendCampaign(
    BuildContext context, {
    required String specialOfferId,
    required CampaignDraft draft,
    String? existingCampaignId,
    ImageProvider? heroImage,
  }) async {
    final messenger = ScaffoldMessenger.of(context);
    final repo = ref.read(offerCampaignRepositoryProvider);
    OfferCampaign? campaign;
    final wasUpdate = existingCampaignId != null;
    try {
      campaign = await _persistCampaignDraft(
        specialOfferId: specialOfferId,
        draft: draft,
        existingCampaignId: existingCampaignId,
      );
    } catch (error) {
      messenger.showSnackBar(
        SnackBar(
          content: Text(_campaignErrorMessage(error, wasUpdate: wasUpdate)),
        ),
      );
      return;
    } finally {
      ref.invalidate(offerCampaignsProvider);
    }
    if (campaign == null || !context.mounted) return;

    final savedCampaign = campaign;
    final confirmed = await showCampaignReviewDialog(
      context,
      campaign: savedCampaign,
      onPreview: () => repo.sendPreview(savedCampaign.id),
      previewErrorMessage: (error) =>
          _legacyCampaignCopyMessage(error) ??
          campaignPreviewErrorMessage(
            campaignErrorCode(error),
            draftWasSaved: true,
          ),
      heroImage: heroImage,
    );
    if (!confirmed || !mounted) {
      messenger.showSnackBar(
        const SnackBar(
          content: Text('Kampanjen är sparad som utkast och inte skickad.'),
        ),
      );
      return;
    }

    try {
      final result = await repo.sendCampaign(savedCampaign.id);
      messenger.showSnackBar(SnackBar(content: Text(result.summaryLine)));
    } catch (error) {
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            _legacyCampaignCopyMessage(error) ??
                _campaignStartErrorMessage(error),
          ),
        ),
      );
    }
  }

  String? _legacyCampaignCopyMessage(Object error) {
    final feedback = campaignCopyError(error);
    if (feedback == null) return null;
    return [
      feedback.message,
      ...feedback.issues.map(describeCampaignCopyIssue),
    ].join('\n');
  }

  Future<void> _generateSpecialOfferImage(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    if (offer.lifecycleStatus == 'archived') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(_specialOfferGenerateImageInactiveMessage),
        ),
      );
      return;
    }

    setState(() => _specialOfferAction = 'generate');
    var generationDispatched = false;
    try {
      final repo = ref.read(studioRepositoryProvider);
      final latestOffer = await ref.refresh(
        teacherSpecialOfferExecutionProvider.future,
      );
      if (!mounted || !context.mounted) return;
      if (latestOffer == null || latestOffer.lifecycleStatus == 'archived') {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(_specialOfferGenerateImageInactiveMessage),
          ),
        );
        return;
      }
      if (latestOffer.activeOutputId != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text(_specialOfferImageAlreadyExistsMessage)),
        );
        return;
      }
      generationDispatched = true;
      final updatedOffer = await repo.generateSpecialOfferImage(
        offer.specialOfferId,
      );
      if (!mounted || !context.mounted) return;
      final message = updatedOffer.lifecycleStatus == 'archived'
          ? _specialOfferGenerateImageInactiveMessage
          : _specialOfferGenerateImageSuccessMessage;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final messenger = ScaffoldMessenger.of(context);
      if (generationDispatched && _isAmbiguousImageTransportError(error)) {
        messenger.showSnackBar(
          const SnackBar(
            content: Text(_specialOfferGenerateImageCheckingMessage),
          ),
        );
        SpecialOfferExecutionState? refreshedOffer;
        try {
          refreshedOffer = await ref.refresh(
            teacherSpecialOfferExecutionProvider.future,
          );
        } catch (_) {
          refreshedOffer = null;
        }
        if (!mounted || !context.mounted) return;
        messenger.hideCurrentSnackBar();
        final completed = _generatedImageIsObservable(
          specialOfferId: offer.specialOfferId,
          current: refreshedOffer,
        );
        messenger.showSnackBar(
          SnackBar(
            content: Text(
              completed
                  ? _specialOfferGenerateImageSuccessMessage
                  : _specialOfferGenerateImageUnknownMessage,
            ),
          ),
        );
      } else {
        messenger.showSnackBar(
          SnackBar(
            content: Text(_specialOfferGenerateImageErrorMessage(error)),
          ),
        );
      }
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _confirmAndRegenerateSpecialOffer(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null || !offer.canRegenerateImage) return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Gör ny bild'),
        content: const Text(
          'Detta kommer ersätta den nuvarande bilden. Vill du fortsätta?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Avbryt'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Fortsätt'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    if (_specialOfferAction != null) return;

    setState(() => _specialOfferAction = 'regenerate');
    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.regenerateSpecialOfferImage(
        offer.specialOfferId,
        confirmOverwrite: true,
      );
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text(_specialOfferGenerateImageSuccessMessage)),
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final messenger = ScaffoldMessenger.of(context);
      if (_isAmbiguousImageTransportError(error)) {
        messenger.showSnackBar(
          const SnackBar(
            content: Text(_specialOfferGenerateImageCheckingMessage),
          ),
        );
        SpecialOfferExecutionState? refreshedOffer;
        try {
          refreshedOffer = await ref.refresh(
            teacherSpecialOfferExecutionProvider.future,
          );
        } catch (_) {
          refreshedOffer = null;
        }
        if (!mounted || !context.mounted) return;
        messenger.hideCurrentSnackBar();
        final completed = _generatedImageIsObservable(
          specialOfferId: offer.specialOfferId,
          previous: offer,
          current: refreshedOffer,
        );
        messenger.showSnackBar(
          SnackBar(
            content: Text(
              completed
                  ? _specialOfferGenerateImageSuccessMessage
                  : _specialOfferGenerateImageUnknownMessage,
            ),
          ),
        );
      } else {
        messenger.showSnackBar(
          SnackBar(
            content: Text(_specialOfferGenerateImageErrorMessage(error)),
          ),
        );
      }
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _uploadSpecialOfferKeyArt(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    if (offer.lifecycleStatus == 'archived') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(_specialOfferGenerateImageInactiveMessage),
        ),
      );
      return;
    }

    final picked = await FilePicker.platform.pickFiles(
      type: FileType.image,
      withData: true,
      allowMultiple: false,
    );
    if (picked == null || picked.files.isEmpty) return;
    final file = picked.files.first;
    final bytes = file.bytes;
    if (bytes == null || bytes.isEmpty) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Filen kunde inte läsas. Försök igen.')),
      );
      return;
    }

    final pickedName = file.name.trim();
    final uploadFilename = pickedName.isNotEmpty ? pickedName : 'bild.jpg';

    if (!mounted || _specialOfferAction != null) return;
    setState(() => _specialOfferAction = 'key_art_upload');
    try {
      final repo = ref.read(studioRepositoryProvider);
      final outcome = await repo.uploadSpecialOfferKeyArt(
        offer.specialOfferId,
        bytes: bytes,
        filename: uploadFilename,
      );
      if (!mounted || !context.mounted) return;
      var offerReadBack = false;
      if (outcome == SpecialOfferUploadOutcome.unconfirmed) {
        try {
          final current = await repo.fetchSpecialOfferExecutionState(
            offer.specialOfferId,
          );
          offerReadBack = current.specialOfferId == offer.specialOfferId;
        } catch (_) {
        }
      }
      if (!mounted || !context.mounted) return;
      final message = switch (outcome) {
        SpecialOfferUploadOutcome.applied =>
          'Din bild är nu erbjudandets bild.',
        SpecialOfferUploadOutcome.sourceSelected =>
          'Din källbild är vald, men kundbilden kunde inte skapas. Spara beskrivningen om den saknas och välj sedan ”Uppdatera erbjudandebilden”.',
        SpecialOfferUploadOutcome.storageFailed =>
          'Bilden kunde inte sparas. Försök ladda upp den igen.',
        SpecialOfferUploadOutcome.moderationRejected =>
          'Bilden godkändes inte. Välj en annan bild.',
        SpecialOfferUploadOutcome.moderationFailed =>
          'Bildgranskningen kunde inte slutföras. Försök igen om en stund.',
        SpecialOfferUploadOutcome.bindingFailed =>
          'Bilden granskades men kunde inte väljas som källbild. Försök igen.',
        SpecialOfferUploadOutcome.unconfirmed when !offerReadBack =>
          'Det gick inte att läsa erbjudandets bildstatus. Öppna erbjudandet igen innan du försöker ladda upp bilden på nytt.',
        SpecialOfferUploadOutcome.unconfirmed =>
          'Det gick inte att bekräfta uppladdningen. Kontrollera bilden i erbjudandet innan du försöker igen.',
      };
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferKeyArtUploadErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _uploadSpecialOfferVideo(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    if (offer.lifecycleStatus == 'archived') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(_specialOfferGenerateImageInactiveMessage),
        ),
      );
      return;
    }
    final picker = widget.specialOfferVideoPicker ?? pickSpecialOfferVideo;
    final SpecialOfferVideoPick? pick;
    try {
      pick = await picker();
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Filen kunde inte läsas. Försök igen.')),
      );
      return;
    }
    if (pick == null) return;
    if (pick.size <= 0) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Filen var tom. Välj en video.')),
      );
      return;
    }
    final pickedName = pick.name.trim();
    final uploadFilename = pickedName.isNotEmpty ? pickedName : 'video.mp4';

    if (!mounted) return;
    _specialOfferVideoPollTimer?.cancel();
    setState(() {
      _specialOfferAction = 'video_upload';
      _specialOfferVideoProgress = 0;
      _specialOfferVideoMessage = 'Videon laddas upp';
    });
    try {
      final repo = ref.read(studioRepositoryProvider);
      final upload = await repo.createSpecialOfferVideoUploadSession(
        offer.specialOfferId,
        filename: uploadFilename,
        mimeType: pick.mimeType,
        sizeBytes: pick.size,
      );
      await repo.uploadSpecialOfferVideo(
        upload,
        data: pick.data,
        contentLength: pick.size,
        contentType: pick.mimeType,
        onProgress: (progress) {
          if (!mounted) return;
          setState(() => _specialOfferVideoProgress = progress.fraction);
        },
      );
      if (!mounted) return;
      setState(() {
        _specialOfferVideoMessage =
            'Videon bearbetas — det kan ta några minuter';
      });
      _startSpecialOfferVideoPolling(offer.specialOfferId);
    } catch (error) {
      if (!mounted || !context.mounted) return;
      setState(() => _specialOfferVideoMessage = null);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferVideoUploadErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        setState(() {
          _specialOfferAction = null;
          _specialOfferVideoProgress = null;
        });
      }
    }
  }

  void _startSpecialOfferVideoPolling(String specialOfferId) {
    _specialOfferVideoPollTimer?.cancel();
    _specialOfferVideoPollTimer = Timer.periodic(
      _specialOfferVideoPollInterval,
      (timer) => _pollSpecialOfferVideoStatus(timer, specialOfferId),
    );
  }

  Future<void> _pollSpecialOfferVideoStatus(
    Timer timer,
    String specialOfferId,
  ) async {
    final SpecialOfferVideoStatus status;
    try {
      status = await ref
          .read(studioRepositoryProvider)
          .readSpecialOfferVideoStatus(specialOfferId);
    } catch (_) {
      timer.cancel();
      if (!mounted) return;
      setState(() {
        _specialOfferVideoMessage = 'Status okänd — öppna dialogen igen';
      });
      return;
    }
    if (!mounted || !timer.isActive) return;
    if (!status.isTerminal) {
      setState(() {
        _specialOfferVideoMessage = _specialOfferVideoStatusText(status);
      });
      return;
    }
    timer.cancel();
    setState(() {
      _specialOfferVideoMessage = _specialOfferVideoStatusText(status);
    });
    ref.invalidate(teacherSpecialOfferExecutionProvider);
  }

  Future<void> _removeSpecialOfferVideo(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    _specialOfferVideoPollTimer?.cancel();
    setState(() => _specialOfferAction = 'video_remove');
    try {
      await ref
          .read(studioRepositoryProvider)
          .removeSpecialOfferVideo(offer.specialOfferId);
      if (!mounted) return;
      setState(() => _specialOfferVideoMessage = 'Videon är borttagen');
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferVideoUploadErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  String _specialOfferVideoStatusText(SpecialOfferVideoStatus status) {
    return switch (status.state) {
      'pending_upload' => 'Videon laddas upp',
      'uploaded' ||
      'processing' => 'Videon bearbetas — det kan ta några minuter',
      'ready' => 'Videon är klar och visas på erbjudandet',
      'rejected' =>
        'Videon avvisades: ${_specialOfferVideoReason(status.failureReason)}',
      'failed' =>
        'Videon kunde inte bearbetas: '
            '${_specialOfferVideoReason(status.failureReason)}',
      'none' => 'Videon är borttagen',
      _ => 'Status okänd — öppna dialogen igen',
    };
  }

  String _specialOfferVideoReason(String? reason) {
    return switch (reason) {
      'special_offer_video_moderation_rejected' =>
        'innehållet godkändes inte. Välj en annan video.',
      'special_offer_video_too_long' =>
        'videon är för lång. Välj en kortare video.',
      'special_offer_video_duration_unavailable' ||
      'special_offer_video_frames_unavailable' =>
        'filen gick inte att läsa som video. Välj en annan fil.',
      _ => 'ett fel uppstod. Ladda upp videon igen.',
    };
  }

  String _specialOfferVideoUploadErrorMessage(Object error) {
    final statusCode = _backendStatusCode(error);
    if (statusCode == 401 || statusCode == 403) {
      return 'Du saknar behörighet att ändra erbjudandets video.';
    }
    if (statusCode == 404 || _backendErrorCode(error) == 'offer_not_active') {
      return _specialOfferGenerateImageInactiveMessage;
    }
    if (statusCode == 413) {
      return 'Videon är för stor. Välj en mindre fil.';
    }
    if (statusCode == 415) {
      return 'Filen är inte en video. Välj en videofil.';
    }
    return 'Videon kunde inte laddas upp. Försök igen om en stund.';
  }

  Future<void> _editSpecialOfferPackageDescription(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    if (offer.lifecycleStatus == 'archived') {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(_specialOfferGenerateImageInactiveMessage),
        ),
      );
      return;
    }

    final current =
        offer.packageDescriptionCurrent?.packageDescription.trim() ?? '';
    final repo = ref.read(studioRepositoryProvider);
    String? previousText;
    late String requestId;
    final saved = await showSpecialOfferPackageDescriptionEditor(
      context,
      initialText: current,
      onSave: (text) async {
        if (text != previousText) {
          requestId = 'special-offer-package-description-manual-${_uuid.v4()}';
          previousText = text;
        }
        await repo.writeSpecialOfferPackageDescription(
          offer.specialOfferId,
          packageDescription: text,
          requestId: requestId,
        );
      },
      onSuggest: offer.productTitleReady
          ? (guidance) => repo.suggestSpecialOfferPackageDescription(
              offer.specialOfferId,
              requestId: 'special-offer-package-description-${_uuid.v4()}',
              teacherDescriptionGuidance: guidance,
            )
          : null,
      errorMessage: _specialOfferPackageDescriptionErrorMessage,
    );
    if (!saved || !mounted) return;
    ref.invalidate(teacherSpecialOfferExecutionProvider);
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Din paketbeskrivning är sparad.')),
    );
  }

  Future<void> _prepareSpecialOffer(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    setState(() => _specialOfferAction = 'prepare');
    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.prepareSpecialOffer(offer.specialOfferId);
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Erbjudandet är förberett.')),
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferPrepareErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _activateSpecialOffer(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    setState(() => _specialOfferAction = 'activate');
    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.activateSpecialOffer(offer.specialOfferId);
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text(_specialOfferActivateSuccessMessage)),
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferActivateErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _confirmAndArchiveSpecialOffer(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (offer.lifecycleStatus == 'archived') return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Arkivera erbjudande'),
        content: const Text(
          'Erbjudandet tas bort från aktiv användning. Historik och revisionsinformation bevaras.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Avbryt'),
          ),
          FilledButton.icon(
            onPressed: () => Navigator.of(context).pop(true),
            icon: const Icon(Icons.archive_outlined),
            label: const Text('Arkivera erbjudande'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    setState(() => _specialOfferAction = 'archive');
    try {
      final repo = ref.read(studioRepositoryProvider);
      await repo.archiveSpecialOffer(offer.specialOfferId);
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Erbjudandet arkiverades.')));
    } catch (error) {
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferArchiveErrorMessage(error))),
      );
    } finally {
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _createAndCopySpecialOfferShareLink(
    BuildContext context,
    SpecialOfferExecutionState offer,
  ) async {
    if (_specialOfferAction != null) return;
    final path =
        '/api/teachers/special-offers/${offer.specialOfferId}/share-link';
    _logShareLinkAuthProbe('click_start', <String, Object?>{
      'method': 'POST',
      'path': path,
      'special_offer_id': offer.specialOfferId,
    });
    setState(() => _specialOfferAction = 'share_link');
    var refreshedAfterSuccess = false;
    try {
      final repo = ref.read(studioRepositoryProvider);
      final link = await repo.createSpecialOfferShareLink(offer.specialOfferId);
      _logShareLinkAuthProbe('click_success', <String, Object?>{
        'method': 'POST',
        'path': path,
      });
      var copied = false;
      try {
        await Clipboard.setData(ClipboardData(text: link.shareUrl));
        copied = true;
      } catch (copyError) {
        _logShareLinkAuthProbe('clipboard_error', <String, Object?>{
          'method': 'POST',
          'path': path,
          'error_type': copyError.runtimeType,
        });
      }
      if (mounted) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
        refreshedAfterSuccess = true;
      }
      if (!mounted || !context.mounted) return;
      await _showSpecialOfferShareLinkDialog(
        context,
        link: link,
        copied: copied,
      );
    } catch (error) {
      _logShareLinkAuthProbe('click_error', <String, Object?>{
        'method': 'POST',
        'path': path,
        'final_status_code': error is DioException
            ? error.response?.statusCode
            : null,
        'error_type': error.runtimeType,
      });
      if (!mounted || !context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_specialOfferShareLinkErrorMessage(error))),
      );
    } finally {
      if (mounted && !refreshedAfterSuccess) {
        ref.invalidate(teacherSpecialOfferExecutionProvider);
        setState(() => _specialOfferAction = null);
      }
    }
  }

  Future<void> _showSpecialOfferShareLinkDialog(
    BuildContext context, {
    required SpecialOfferShareLink link,
    required bool copied,
  }) {
    var copySucceeded = copied;
    var copyInProgress = false;

    return showDialog<void>(
      context: context,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            Future<void> copyLink() async {
              setDialogState(() => copyInProgress = true);
              try {
                await Clipboard.setData(ClipboardData(text: link.shareUrl));
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  copySucceeded = true;
                  copyInProgress = false;
                });
              } catch (_) {
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  copySucceeded = false;
                  copyInProgress = false;
                });
              }
            }

            return AlertDialog(
              title: const Text('Dela erbjudandelänk'),
              content: SizedBox(
                width: 520,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      copySucceeded
                          ? _specialOfferShareLinkSuccessMessage
                          : _specialOfferShareLinkCopyFailedMessage,
                    ),
                    const SizedBox(height: 16),
                    const Text('Länk'),
                    const SizedBox(height: 8),
                    DecoratedBox(
                      decoration: BoxDecoration(
                        border: Border.all(
                          color: Theme.of(context).colorScheme.outlineVariant,
                        ),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: SelectableText(link.shareUrl),
                      ),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'Giltig till ${_formatShareLinkExpiry(link.expiresAt)}',
                    ),
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.of(dialogContext).pop(),
                  child: const Text('Stäng'),
                ),
                TextButton.icon(
                  onPressed: () async {
                    await launchUrlString(
                      link.shareUrl,
                      mode: LaunchMode.externalApplication,
                    );
                  },
                  icon: const Icon(Icons.open_in_new),
                  label: const Text('Öppna länk'),
                ),
                FilledButton.icon(
                  onPressed: copyInProgress ? null : copyLink,
                  icon: const Icon(Icons.copy),
                  label: Text(copyInProgress ? 'Kopierar...' : 'Kopiera'),
                ),
              ],
            );
          },
        );
      },
    );
  }

  String _formatShareLinkExpiry(DateTime value) {
    final local = value.toLocal();
    String twoDigits(int input) => input.toString().padLeft(2, '0');
    return '${local.year}-${twoDigits(local.month)}-${twoDigits(local.day)} '
        '${twoDigits(local.hour)}:${twoDigits(local.minute)}';
  }

  bool _isValidEmail(String value) {
    final regex = RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$');
    return regex.hasMatch(value);
  }

  String _invitationSubmissionErrorMessage(Object error) {
    switch (_backendErrorCode(error)) {
      case 'EMAIL_TRANSPORT_UNAVAILABLE':
        return 'Inbjudan kunde inte skickas just nu. Försök igen om en stund.';
      case 'EMAIL_DELIVERY_FAILED':
        return 'Inbjudan kunde inte levereras via e-post.';
      case 'INVITATION_INVALID_INPUT':
        return 'Kontrollera e-postadressen och längden för inbjudan.';
      case 'INVITATION_NO_ENTITLEMENT':
        return 'Inbjudan saknar medlemskap eller kursåtkomst.';
    }
    return 'Kunde inte skicka inbjudan.';
  }

  String _directAccessSubmissionErrorMessage(Object error) {
    switch (_backendErrorCode(error)?.toLowerCase()) {
      case 'unknown_user':
        return 'Ingen befintlig medlem hittades med den e-postadressen.';
      case 'ambiguous_user':
        return 'Flera medlemmar matchar e-postadressen. Be support kontrollera kontot.';
      case 'deleted_user':
        return 'Medlemmen är borttagen och kan inte få tillgång.';
      case 'inactive_user':
        return 'Medlemmen är inte aktiv och kan inte få tillgång.';
      case 'ownership_violation':
        return 'Du kan bara ge tillgång till dina egna kurser.';
      case 'course_not_purchase_classified':
        return 'Direkt tillgång kan bara ges till betalkurser.';
      case 'empty_grant':
        return 'Välj medlemskap eller minst en kursfamilj eller kurs.';
      case 'membership_blocked_provider':
        return 'Det här medlemskapet ingår i ett köp och kan inte ändras här.';
      case 'duplicate_request_conflict':
        return 'Samma begäran har skickats med annat innehåll. Ladda om och försök igen.';
      case 'invalid_request':
      case 'invalid_target_selector':
        return 'Kontrollera e-post, orsak och valda tillgångar.';
      case 'invalid_course':
        return 'En vald kurs kunde inte hittas.';
      case 'invalid_course_family':
        return 'En vald kursfamilj kunde inte hittas.';
      case 'grant_failed':
        return 'Tillgången kunde inte ges just nu. Försök igen.';
    }
    return 'Tillgången kunde inte ges just nu.';
  }

  String? _backendErrorCode(Object error) {
    if (error is! DioException) {
      return null;
    }
    final payload = error.response?.data;
    if (payload is! Map) {
      return null;
    }
    final detail = payload['detail'];
    if (detail is Map) {
      final code = detail['error_code'] ?? detail['code'];
      if (code is String && code.trim().isNotEmpty) {
        return code.trim();
      }
    } else if (detail is String && detail.trim().isNotEmpty) {
      return detail.trim();
    }
    final code = payload['error_code'] ?? payload['code'];
    if (code is String && code.trim().isNotEmpty) {
      return code.trim();
    }
    return null;
  }

  int? _backendStatusCode(Object error) {
    if (error is! DioException) {
      return null;
    }
    return error.response?.statusCode;
  }

  String _specialOfferGenerateImageErrorMessage(Object error) {
    final statusCode = _backendStatusCode(error);
    if (statusCode == 401 || statusCode == 403) {
      return _specialOfferGenerateImagePermissionMessage;
    }
    if (statusCode == 404) {
      return _specialOfferGenerateImageInactiveMessage;
    }

    switch (_backendErrorCode(error)) {
      case 'forbidden':
      case 'unauthorized':
      case 'permission_denied':
      case 'offer_not_owned':
      case 'special_offer_not_owned':
        return _specialOfferGenerateImagePermissionMessage;
      case 'offer_not_active':
      case 'offer_already_archived':
      case 'offer_not_found':
      case 'special_offer_not_found':
        return _specialOfferGenerateImageInactiveMessage;
      case 'image_sources_not_ready':
      case 'special_offer_source_invalid_media':
      case 'special_offer_source_missing_cover':
      case 'special_offer_source_not_ready':
      case 'special_offer_invalid_course_count':
      case 'special_offer_source_invalid_group_position':
      case 'campaign_reference_missing':
      case 'campaign_reference_hash_missing':
      case 'campaign_reference_not_ready':
      case 'campaign_output_not_current':
      case 'campaign_moderation_rejected':
      case 'package_description_not_current':
      case 'activation_requires_prepared':
      case 'activation_course_refs_invalid':
      case 'activation_readiness_unavailable':
      case 'key_art_prompt_blocked':
      case 'key_art_moderation_rejected':
        return _specialOfferGenerateImageReadinessMessage;
      case 'campaign_provider_not_enabled':
      case 'campaign_provider_invalid_config':
      case 'campaign_model_unavailable':
      case 'campaign_provider_failed':
      case 'campaign_storage_failed':
      case 'campaign_composition_failed':
      case 'campaign_binding_failed':
      case 'provider_unavailable':
      case 'key_art_generation_failed':
      case 'key_art_binding_failed':
      case 'special_offer_domain_unavailable':
        return _specialOfferGenerateImageProviderMessage;
    }
    if (statusCode != null && statusCode >= 500) {
      return _specialOfferGenerateImageProviderMessage;
    }
    return _specialOfferGenerateImageGenericMessage;
  }

  bool _isAmbiguousImageTransportError(Object error) {
    if (error is! DioException || error.response != null) {
      return false;
    }
    return switch (error.type) {
      DioExceptionType.connectionTimeout ||
      DioExceptionType.sendTimeout ||
      DioExceptionType.receiveTimeout ||
      DioExceptionType.connectionError => true,
      _ => false,
    };
  }

  bool _generatedImageIsObservable({
    required String specialOfferId,
    required SpecialOfferExecutionState? current,
    SpecialOfferExecutionState? previous,
  }) {
    if (current == null || current.specialOfferId != specialOfferId) {
      return false;
    }
    if (!current.usableImage ||
        !current.compositeCurrent ||
        !current.imageCurrent) {
      return false;
    }
    if (previous == null) {
      return true;
    }
    final previousMediaId = previous.activeMediaAssetId?.trim();
    final currentMediaId = current.activeMediaAssetId?.trim();
    return currentMediaId != null &&
        currentMediaId.isNotEmpty &&
        currentMediaId != previousMediaId;
  }

  String _specialOfferActivateErrorMessage(Object error) {
    final statusCode = _backendStatusCode(error);
    if (statusCode == 401 || statusCode == 403) {
      return 'Du saknar behörighet att aktivera erbjudandet.';
    }
    if (statusCode == 404) {
      return _specialOfferGenerateImageInactiveMessage;
    }

    switch (_backendErrorCode(error)) {
      case 'offer_not_active':
      case 'offer_not_found':
      case 'special_offer_not_found':
        return _specialOfferGenerateImageInactiveMessage;
      case 'activation_requires_prepared':
      case 'image_required':
      case 'image_version_stale':
      case 'image_binding_stale':
      case 'campaign_reference_not_ready':
      case 'package_description_not_current':
      case 'stripe_mapping_required':
      case 'not_sellable':
      case 'activation_course_refs_invalid':
      case 'activation_readiness_unavailable':
        return _specialOfferActivationBlockedText(_backendErrorCode(error));
      case 'offer_not_owned':
      case 'special_offer_forbidden':
      case 'forbidden':
        return 'Du saknar behörighet att aktivera erbjudandet.';
    }
    return _specialOfferActivateGenericMessage;
  }

  String _specialOfferPrepareErrorMessage(Object error) {
    switch (_backendErrorCode(error)) {
      case 'offer_not_found':
        return 'Erbjudandet kunde inte hittas.';
      case 'offer_not_active':
        return 'Erbjudandet är inte aktivt.';
      case 'invalid_selected_courses':
        return 'Kontrollera kurserna i erbjudandet.';
      case 'invalid_offer_price':
        return 'Kontrollera priset i erbjudandet.';
      case 'invalid_currency':
        return 'Valutan kunde inte användas.';
      case 'image_sources_not_ready':
        return 'Kursbilderna är inte redo ännu.';
      case 'image_prepare_failed':
        return 'Erbjudandebilden kunde inte förberedas.';
      case 'stripe_product_sync_failed':
      case 'stripe_price_sync_failed':
        return 'Betalningen kunde inte förberedas.';
      case 'prepare_failed':
        return 'Erbjudandet kunde inte förberedas.';
    }
    return 'Erbjudandet kunde inte förberedas.';
  }

  String _specialOfferKeyArtUploadErrorMessage(Object error) {
    final statusCode = _backendStatusCode(error);
    if (statusCode == 401 || statusCode == 403) {
      return 'Du saknar behörighet att ändra erbjudandets bild.';
    }
    if (statusCode == 404) {
      return _specialOfferGenerateImageInactiveMessage;
    }
    if (statusCode == 413) {
      return 'Bilden är för stor. Välj en fil under 25 MB.';
    }

    switch (_backendErrorCode(error)) {
      case 'key_art_upload_empty_file':
        return 'Filen var tom. Välj en bild och försök igen.';
      case 'key_art_upload_file_too_large':
        return 'Bilden är för stor. Välj en fil under 25 MB.';
      case 'key_art_upload_unreadable_image':
        return 'Filen gick inte att läsa som en bild. Välj en JPEG eller PNG.';
      case 'key_art_upload_image_too_small':
        return 'Bilden är för liten. Välj en bild som är minst 640 pixlar på '
            'kortaste sidan.';
      case 'key_art_moderation_rejected':
      case 'key_art_moderation_blocked':
        return 'Bilden godkändes inte. Välj en annan bild.';
      case 'offer_not_owned':
      case 'special_offer_forbidden':
        return 'Du saknar behörighet att ändra erbjudandets bild.';
      case 'offer_not_active':
      case 'offer_not_found':
      case 'special_offer_not_found':
        return _specialOfferGenerateImageInactiveMessage;
      case 'product_title_required':
        return 'Spara en rubrik innan du lägger upp en bild.';
    }
    return 'Bilden kunde inte laddas upp. Försök igen om en stund.';
  }

  String _specialOfferPackageDescriptionErrorMessage(
    Object error, {
    required bool saving,
  }) {
    final statusCode = _backendStatusCode(error);
    final permission = saving
        ? 'Du saknar behörighet att spara beskrivningen för erbjudandet.'
        : 'Du saknar behörighet att ta fram ett textförslag för erbjudandet.';
    final generic = saving
        ? 'Beskrivningen kunde inte sparas. Din text finns kvar. Försök igen.'
        : 'Textförslaget kunde inte hämtas. Försök igen.';
    if (statusCode == 401) {
      return saving
          ? 'Din text finns kvar. Kontrollera inloggningen och tryck på Spara beskrivningen igen.'
          : 'Kontrollera inloggningen och försök hämta förslaget igen.';
    }
    if (statusCode == 403) {
      return permission;
    }
    if (statusCode == 404) {
      return _specialOfferGenerateImageInactiveMessage;
    }

    switch (_backendErrorCode(error)) {
      case 'offer_not_owned':
      case 'special_offer_forbidden':
      case 'forbidden':
      case 'permission_denied':
        return permission;
      case 'offer_not_active':
      case 'offer_not_found':
      case 'special_offer_not_found':
        return _specialOfferGenerateImageInactiveMessage;
      case 'product_title_required':
      case 'package_description_product_title_required':
      case 'package_description_courses_required':
      case 'package_description_invalid_course_ordering':
      case 'package_description_course_title_required':
      case 'package_description_input_unavailable':
        return _specialOfferPackageDescriptionReadinessMessage;
      case 'education_package_copy_conflict':
        return 'Kontrollera språk och villkor i beskrivningen. Pris, rabatt och '
            'medlemstid visas automatiskt i erbjudandets faktaruta.';
      case 'package_description_not_current':
      case 'package_description_moderation_rejected':
      case 'package_description_moderation_blocked':
      case 'package_description_blocked_claim':
        return 'Paketbeskrivningen kunde inte godkännas.';
      case 'package_description_provider_unavailable':
      case 'package_description_persistence_failed':
      case 'package_description_binding_failed':
      case 'special_offer_domain_unavailable':
        return generic;
    }
    return generic;
  }

  String _specialOfferArchiveErrorMessage(Object error) {
    switch (_backendErrorCode(error)) {
      case 'offer_not_found':
        return 'Erbjudandet kunde inte hittas.';
      case 'offer_not_owned':
        return 'Du kan inte arkivera det här erbjudandet.';
      case 'offer_already_archived':
        return 'Erbjudandet är redan arkiverat.';
      case 'invalid_lifecycle_transition':
      case 'offer_not_active':
        return 'Erbjudandet kan inte arkiveras i nuvarande status.';
    }
    return 'Erbjudandet kunde inte arkiveras.';
  }

  String _specialOfferShareLinkErrorMessage(Object error) {
    final statusCode = _backendStatusCode(error);
    if (statusCode == 401 || statusCode == 403) {
      return _specialOfferGenerateImagePermissionMessage;
    }
    if (statusCode == 404) {
      return _specialOfferGenerateImageInactiveMessage;
    }
    switch (_backendErrorCode(error)) {
      case 'special_offer_share_link_not_owned':
      case 'offer_not_owned':
      case 'special_offer_not_owned':
        return _specialOfferGenerateImagePermissionMessage;
      case 'offer_not_active':
      case 'offer_not_sellable':
      case 'offer_checkout_not_ready':
      case 'commerce_not_enabled':
      case 'special_offer_commerce_not_enabled':
      case 'special_offer_checkout_disabled':
        return _specialOfferGenerateImageReadinessMessage;
    }
    return _specialOfferShareLinkGenericMessage;
  }

  static String _coursePositionLabel(CourseStudio course) {
    if (course.groupPosition <= 0) return 'Introduktion';
    return 'Steg ${course.groupPosition}';
  }

  String _courseReleaseLabel(CourseStudio course) {
    if (!course.dripEnabled) return 'Tillgänglig direkt';
    final interval = course.dripIntervalDays;
    if (interval == null) return 'Publiceras stegvis';
    return 'Publiceras med $interval dagars mellanrum';
  }

  String _specialOfferStatusLabel(
    SpecialOfferExecutionState offer, {
    required bool preparing,
    required bool activating,
  }) {
    if (preparing) return 'förbereder';
    if (activating) return 'aktiverar';
    if (offer.lifecycleStatus != 'active') {
      switch (offer.lifecycleStatus) {
        case 'draft':
          return 'utkast';
        case 'prepared':
          return offer.activationReady
              ? 'redo att aktiveras'
              : 'behöver kompletteras';
        case 'archived':
          return 'arkiverat';
      }
      return 'status uppdateras automatiskt';
    }
    final blockedReason = offer.blockedReason?.trim();
    if (blockedReason != null && blockedReason.isNotEmpty) {
      switch (blockedReason) {
        case 'image_required':
          return 'bild krävs';
        case 'product_title_required':
          return 'rubrik krävs';
        case 'stripe_mapping_required':
          return 'betalning behöver förberedas';
        case 'prepare_required':
          return 'behöver förberedas';
        case 'offer_not_active':
          return 'inte aktivt';
      }
      return 'status uppdateras automatiskt';
    }
    if (offer.checkoutReady) return 'redo att delas';
    if (offer.sellable) return 'redo för köp';
    if (offer.prepared) return 'förberett';
    return 'inte förberett';
  }

  IconData _specialOfferStatusIcon(
    SpecialOfferExecutionState offer, {
    required bool preparing,
    required bool activating,
  }) {
    if (preparing) return Icons.hourglass_top_outlined;
    if (activating) return Icons.hourglass_top_outlined;
    if (offer.lifecycleStatus == 'archived') return Icons.archive_outlined;
    if (offer.lifecycleStatus == 'draft') return Icons.edit_note_outlined;
    if (offer.lifecycleStatus == 'prepared' && offer.activationReady) {
      return Icons.play_circle_outline;
    }
    if (offer.checkoutReady || offer.sellable || offer.prepared) {
      return Icons.check_circle_outline;
    }
    if ((offer.blockedReason ?? '').trim().isNotEmpty) {
      return Icons.error_outline;
    }
    return Icons.pending_actions_outlined;
  }

  static String? specialOfferMissingStepForCheckout(
    SpecialOfferExecutionState offer,
  ) {
    if (offer.checkoutReady) return null;
    if (offer.lifecycleStatus == 'archived') {
      return 'Erbjudandet är arkiverat.';
    }
    if (!offer.productTitleReady) {
      return 'Rubriken saknas. Öppna "Redigera erbjudande" och spara en '
          'rubrik.';
    }
    if (!offer.usableImage) {
      return switch (offer.imageFailureReason) {
        'special_offer_image_moderation_rejected' =>
          'Den valda bilden kunde inte godkännas. Välj en annan bild.',
        'special_offer_image_invalid' ||
        'special_offer_image_not_ready' ||
        'special_offer_image_storage_unavailable' ||
        'special_offer_image_integrity_mismatch' =>
          'Den valda bilden kan inte användas. Välj en annan bild eller '
              'ladda upp den igen.',
        _ =>
          'Lägg till eller välj en bild för erbjudandet. Du kan också '
              'generera en bild om du vill.',
      };
    }
    if (!offer.usablePackageDescription) {
      return switch (offer.packageFailureReason) {
        'special_offer_package_description_missing' ||
        'special_offer_package_description_unbound' =>
          'Skriv, välj eller generera en paketbeskrivning.',
        _ =>
          'Den valda paketbeskrivningen kan inte användas. Ändra texten '
              'eller välj en annan.',
      };
    }
    if (!offer.compositeCurrent) {
      return 'Erbjudandebilden för köpsidan behöver uppdateras.';
    }
    if (!offer.commerceMappingCurrent) {
      return 'Pris, valuta eller kursinnehåll har ändrats. Tryck på '
          'Förbered erbjudande för att synkronisera betalningen.';
    }
    if (offer.lifecycleStatus != 'active') {
      return 'Erbjudandet är inte aktivt.';
    }
    if (!offer.sellable) {
      return 'Erbjudandet går inte att köpa just nu.';
    }
    return 'Erbjudandets aktuella läge kunde inte bekräftas.';
  }

  static String? specialOfferMissingStepForCampaign(
    SpecialOfferExecutionState offer,
  ) {
    if (offer.campaignEligible) return null;
    if (offer.campaignReady && !offer.campaignEligible) {
      return switch (offer.campaignEligibilityReason) {
        'special_offer_public_customer_composite_unavailable' =>
          'Erbjudandets publika sida kan inte öppnas just nu. Åtgärda '
              'paketbilden och försök igen.',
        'special_offer_public_included_courses_unavailable' =>
          'Erbjudandets publika sida kan inte öppnas just nu. Lägg till '
              'minst en kurs i erbjudandet och försök igen.',
        'special_offer_public_package_description_unavailable' =>
          'Erbjudandets publika sida kan inte öppnas just nu. Åtgärda '
              'paketbeskrivningen och försök igen.',
        _ =>
          'Erbjudandets publika sida kan inte öppnas just nu. Åtgärda '
              'paketbilden eller kursinnehållet och försök igen.',
      };
    }
    if (offer.lifecycleStatus == 'archived') {
      return 'Erbjudandet är arkiverat.';
    }
    if (!offer.productTitleReady) {
      return 'Erbjudandet saknar rubrik. Spara en rubrik i Redigera '
          'erbjudande.';
    }
    if (!offer.usableImage) {
      return 'Erbjudandet behöver en användbar bild. Lägg till eller välj '
          'en bild.';
    }
    if (!offer.usablePackageDescription) {
      return 'Erbjudandet behöver en paketbeskrivning. Skriv, välj eller '
          'generera en.';
    }
    if (!offer.commerceMappingCurrent) {
      return 'Pris, valuta eller kursinnehåll har ändrats. Tryck på '
          'Förbered erbjudande för att synkronisera betalningen.';
    }
    if (offer.lifecycleStatus != 'active') {
      return 'Erbjudandet är inte aktivt. Aktivera det innan du gör en '
          'kampanj.';
    }
    if (!offer.sellable) {
      return 'Erbjudandet går inte att köpa just nu.';
    }
    return 'Erbjudandets kampanjberedskap kunde inte bekräftas.';
  }

  String? _activeButUnbuyableText(SpecialOfferExecutionState offer) {
    if (offer.lifecycleStatus != 'active' || offer.checkoutReady) return null;
    final missing = specialOfferMissingStepForCheckout(offer);
    return 'Erbjudandet går inte att köpa just nu. Dina elever ser Avelis '
        'ordinarie erbjudande i familjen så länge. '
        '${missing ?? 'Tryck "Förbered erbjudande".'}';
  }

  String _specialOfferStatusText(SpecialOfferExecutionState offer) {
    final status = offer.commerceStatus?.trim();
    final blockedReason = offer.blockedReason?.trim();
    final activationBlockedReason = offer.activationBlockedReason?.trim();
    if (offer.lifecycleStatus == 'archived') {
      return 'Erbjudandet är inte aktivt.';
    }
    final unbuyable = _activeButUnbuyableText(offer);
    if (unbuyable != null) return unbuyable;
    if (offer.lifecycleStatus == 'prepared' && offer.activationReady) {
      return 'Erbjudandet är redo att aktiveras.';
    }
    if (activationBlockedReason != null &&
        activationBlockedReason.isNotEmpty &&
        offer.lifecycleStatus != 'active') {
      return _specialOfferActivationBlockedText(activationBlockedReason);
    }
    if (offer.checkoutReady) return 'Redo för senare aktivering.';
    switch (blockedReason?.isNotEmpty == true ? blockedReason : status) {
      case 'product_title_required':
        return 'Lägg till en rubrik innan du förbereder erbjudandet.';
      case 'package_description_not_current':
        return 'Specialerbjudandet kräver uppdaterad paketbeskrivning.';
      case 'image_required':
        return offer.activeOutputId == null
            ? 'Skapa en erbjudandebild innan du fortsätter.'
            : 'Erbjudandebilden behöver uppdateras innan du fortsätter.';
      case 'campaign_reference_not_ready':
        return 'Kursbilden behöver uppdateras innan erbjudandet kan aktiveras.';
      case 'activation_required':
        return 'Erbjudandet är förberett men inte aktiverat.';
      case 'prepare_required':
        return 'Förbered erbjudandet igen innan du använder det.';
      case 'stripe_mapping_required':
        return 'Förbered betalningen innan du aktiverar erbjudandet.';
      case 'offer_not_active':
        return 'Erbjudandet är inte aktivt.';
    }
    if (status != null && status.isNotEmpty) {
      return 'Status uppdateras automatiskt.';
    }
    return 'Status uppdateras automatiskt.';
  }

  String _specialOfferActivationBlockedText(String? reason) {
    switch (reason?.trim()) {
      case 'activation_requires_prepared':
      case 'prepare_required':
        return 'Förbered erbjudandet innan du aktiverar det.';
      case 'product_title_required':
        return 'Rubrik saknas. Spara en rubrik innan aktivering.';
      case 'package_description_not_current':
        return 'Specialerbjudandet kräver uppdaterad paketbeskrivning.';
      case 'image_required':
      case 'image_version_stale':
      case 'image_binding_stale':
        return 'Erbjudandebilden är inte aktuell.';
      case 'campaign_reference_not_ready':
        return 'Kursbilden behöver uppdateras innan erbjudandet kan aktiveras.';
      case 'stripe_mapping_required':
        return 'Förbered erbjudandet så att betalningen blir klar.';
      case 'activation_course_refs_invalid':
        return 'En eller flera valda kurser kan inte användas. Kontrollera kursvalet.';
      case 'activation_readiness_unavailable':
        return 'Erbjudandets status kunde inte kontrolleras. Försök igen om en stund.';
      case 'not_sellable':
        return 'Erbjudandet är inte redo för köp ännu. Kontrollera vad som behöver förberedas.';
      case 'offer_not_active':
        return _specialOfferGenerateImageInactiveMessage;
    }
    return _specialOfferActivateGenericMessage;
  }

  Widget _buildSpecialOfferImageFrame(
    BuildContext context, {
    required ThemeData theme,
    required SpecialOfferExecutionState offer,
    required bool compact,
  }) {
    final placeholder = Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.image_outlined,
            size: compact ? 28 : 42,
            color: theme.colorScheme.onSurfaceVariant,
          ),
          if (!compact) ...[
            const SizedBox(height: 10),
            Text(
              'Ingen erbjudandebild ännu.',
              style: theme.textTheme.bodyMedium,
            ),
          ],
        ],
      ),
    );

    return DecoratedBox(
      key: ValueKey(
        compact
            ? 'special-offer-compact-image-frame'
            : 'special-offer-expanded-image-frame',
      ),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: EdgeInsets.all(compact ? 4 : 8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            offer.hasRenderableImage
                ? SpecialOfferImagePreview(
                    resolvedUrl: offer.image!.resolvedUrl!.trim(),
                    aspectRatio: offer.backendImageAspectRatio,
                  )
                : AspectRatio(
                    aspectRatio: SpecialOfferImagePreview.resolvedAspectRatio(
                      offer.backendImageAspectRatio,
                    ),
                    child: placeholder,
                  ),
            if (!compact && offer.lifecycleStatus != 'archived')
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Wrap(
                      alignment: WrapAlignment.end,
                      spacing: 4,
                      children: [
                        TextButton.icon(
                          key: const ValueKey(
                            'special-offer-key-art-upload-button',
                          ),
                          style: TextButton.styleFrom(
                            visualDensity: VisualDensity.compact,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 4,
                            ),
                          ),
                          onPressed: _specialOfferAction != null
                              ? null
                              : () => _uploadSpecialOfferKeyArt(context, offer),
                          icon: _specialOfferAction == 'key_art_upload'
                              ? const SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.upload_outlined, size: 16),
                          label: const Text(
                            'Lägg upp egen bild',
                            style: TextStyle(fontSize: 12),
                          ),
                        ),
                        TextButton.icon(
                          key: const ValueKey(
                            'special-offer-video-upload-button',
                          ),
                          style: TextButton.styleFrom(
                            visualDensity: VisualDensity.compact,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 8,
                              vertical: 4,
                            ),
                          ),
                          onPressed: _specialOfferAction != null
                              ? null
                              : () => _uploadSpecialOfferVideo(context, offer),
                          icon: _specialOfferAction == 'video_upload'
                              ? const SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.video_call_outlined, size: 16),
                          label: Text(
                            _specialOfferAction == 'video_upload' &&
                                    _specialOfferVideoProgress != null
                                ? 'Laddar upp '
                                      '${(_specialOfferVideoProgress! * 100).round()} %'
                                : 'Ladda upp video',
                            style: const TextStyle(fontSize: 12),
                          ),
                        ),
                        if (offer.video != null)
                          TextButton.icon(
                            key: const ValueKey(
                              'special-offer-video-remove-button',
                            ),
                            style: TextButton.styleFrom(
                              visualDensity: VisualDensity.compact,
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 4,
                              ),
                            ),
                            onPressed: _specialOfferAction != null
                                ? null
                                : () =>
                                      _removeSpecialOfferVideo(context, offer),
                            icon: const Icon(Icons.delete_outline, size: 16),
                            label: const Text(
                              'Ta bort video',
                              style: TextStyle(fontSize: 12),
                            ),
                          ),
                      ],
                    ),
                    if (_specialOfferVideoMessage != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 2, right: 8),
                        child: Text(
                          _specialOfferVideoMessage!,
                          key: const ValueKey('special-offer-video-status'),
                          textAlign: TextAlign.end,
                          style: const TextStyle(fontSize: 12),
                        ),
                      ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }

  List<Widget> _specialOfferBadges({
    required SpecialOfferExecutionState offer,
    required IconData statusIcon,
    required String statusLabel,
  }) {
    return [
      _CourseBadge(icon: Icons.sell_outlined, label: offer.formattedPrice),
      _CourseBadge(icon: statusIcon, label: statusLabel),
      _CourseBadge(
        icon: Icons.collections_outlined,
        label: '${offer.courseIds.length} kurser',
      ),
      _CourseBadge(
        icon: offer.imageCurrent ? Icons.image_outlined : Icons.update_outlined,
        label: offer.imageCurrent ? 'bild aktuell' : 'bild behöver uppdateras',
      ),
      _CourseBadge(
        icon: offer.productDescriptionReady
            ? Icons.auto_stories_outlined
            : Icons.pending_actions_outlined,
        label: offer.productDescriptionReady
            ? 'paketbeskrivning aktuell'
            : 'paketbeskrivning behöver uppdateras',
      ),
    ];
  }

  Widget _buildSpecialOfferProductFields(
    BuildContext context, {
    required ThemeData theme,
    required SpecialOfferExecutionState offer,
    required bool includeDescription,
  }) {
    final productTagline = offer.productTagline;
    final productTitle = offer.productTitle;
    final productDescription = offer.productDescription;
    final packageDescription = offer
        .packageDescriptionCurrent
        ?.packageDescription
        .trim();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (productTagline != null && productTagline.isNotEmpty) ...[
          Text(
            productTagline,
            style: theme.textTheme.labelLarge?.copyWith(
              color: theme.colorScheme.primary,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 6),
        ],
        if (productTitle != null && productTitle.isNotEmpty) ...[
          Text(
            productTitle,
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 8),
        ],
        if (includeDescription &&
            productDescription != null &&
            productDescription.isNotEmpty) ...[
          Text(productDescription, style: theme.textTheme.bodyMedium),
          const SizedBox(height: 12),
        ],
        if (includeDescription && offer.lifecycleStatus != 'archived') ...[
          FilledButton.icon(
            key: const ValueKey(
              'special-offer-package-description-edit-button',
            ),
            onPressed: _specialOfferAction != null
                ? null
                : () => _editSpecialOfferPackageDescription(context, offer),
            icon: const Icon(Icons.edit_outlined),
            label: Text(
              packageDescription == null || packageDescription.isEmpty
                  ? 'Skriv paketbeskrivning'
                  : 'Redigera paketbeskrivning',
            ),
          ),
          const SizedBox(height: 2),
          Text(
            packageDescription == null || packageDescription.isEmpty
                ? 'Ingen paketbeskrivning ännu.'
                : packageDescription,
            style: packageDescription == null || packageDescription.isEmpty
                ? theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                    fontStyle: FontStyle.italic,
                  )
                : theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: 12),
        ] else if (includeDescription &&
            packageDescription != null &&
            packageDescription.isNotEmpty) ...[
          Text(
            'Paketbeskrivning',
            style: theme.textTheme.labelLarge?.copyWith(
              color: theme.colorScheme.primary,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 6),
          Text(packageDescription, style: theme.textTheme.bodyMedium),
          const SizedBox(height: 12),
        ],
        if (!offer.productTitleReady) ...[
          Text(
            'Rubrik saknas. Spara en rubrik innan du förbereder erbjudandet.',
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.error,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 12),
        ],
      ],
    );
  }

  Widget _buildSpecialOfferActions(
    BuildContext context, {
    required List<CourseStudio> courses,
    required SpecialOfferExecutionState offer,
    required bool canOpenOfferEditor,
    required bool generatingImage,
    required bool regeneratingImage,

    required bool preparingOffer,
    required bool activatingOffer,
    required bool archivingOffer,
    required bool creatingShareLink,
  }) {
    if (offer.lifecycleStatus == 'archived') {
      return const SizedBox.shrink();
    }
    final canEditOffer = canOpenOfferEditor && _specialOfferAction == null;
    final canCreateShareLink =
        offer.lifecycleStatus == 'active' &&
        offer.sellable &&
        offer.checkoutReady &&
        offer.productSurfaceReadyForDiscovery;
    final showGenerationAdvisory =
        offer.generationContextStale ||
        offer.advisoryCodes.contains('generation_context_stale') ||
        offer.advisoryCodes.contains('special_offer_generation_context_stale');
    final needsPrepare =
        offer.usableImage &&
        offer.usablePackageDescription &&
        (!offer.compositeCurrent || !offer.commerceMappingCurrent);

    return Wrap(
      spacing: 12,
      runSpacing: 12,
      children: [
        TextButton.icon(
          onPressed: canEditOffer
              ? () => _editSpecialOffer(
                  context,
                  courses: courses,
                  currentOffer: offer,
                )
              : null,
          icon: const Icon(Icons.edit_outlined),
          label: const Text('Redigera erbjudande'),
        ),
        if (!offer.usableImage)
          GradientButton.icon(
            onPressed: generatingImage
                ? null
                : () => _generateSpecialOfferImage(context, offer),
            icon: generatingImage
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.auto_awesome_outlined),
            label: Text(
              generatingImage ? 'Genererar bild...' : 'Generera bild',
            ),
          ),
        if (offer.canRegenerateImage)
          GradientButton.icon(
            onPressed: _specialOfferAction != null
                ? null
                : () => _confirmAndRegenerateSpecialOffer(context, offer),
            icon: regeneratingImage
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.refresh_outlined),
            label: Text(regeneratingImage ? 'Gör ny bild...' : 'Gör ny bild'),
          ),
        if (showGenerationAdvisory)
          const SizedBox(
            width: 420,
            child: Text(
              'Innehållet har ändrats sedan det genererades. Du kan '
              'generera om det om du vill.',
            ),
          ),
        if (offer.lifecycleStatus == 'prepared')
          GradientButton.icon(
            onPressed: _specialOfferAction != null || !offer.activationReady
                ? null
                : () => _activateSpecialOffer(context, offer),
            icon: activatingOffer
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.play_circle_outline),
            label: Text(
              activatingOffer
                  ? 'Aktiverar erbjudande...'
                  : 'Aktivera erbjudande',
            ),
          ),
        if (canCreateShareLink)
          TextButton.icon(
            onPressed: _specialOfferAction != null
                ? null
                : () => _createAndCopySpecialOfferShareLink(context, offer),
            icon: creatingShareLink
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.link_outlined),
            label: Text(
              creatingShareLink
                  ? 'Skapar erbjudandelänk...'
                  : 'Kopiera erbjudandelänk',
            ),
          ),
        TextButton.icon(
          onPressed: _specialOfferAction != null
              ? null
              : () => _confirmAndArchiveSpecialOffer(context, offer),
          icon: archivingOffer
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.archive_outlined),
          label: Text(
            archivingOffer ? 'Arkiverar erbjudande...' : 'Arkivera erbjudande',
          ),
        ),
        if (needsPrepare)
          GradientButton.icon(
            onPressed: _specialOfferAction != null
                ? null
                : () => _prepareSpecialOffer(context, offer),
            icon: preparingOffer
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.task_alt_outlined),
            label: Text(
              preparingOffer
                  ? 'Förbereder erbjudande...'
                  : !offer.compositeCurrent
                  ? 'Uppdatera erbjudandebilden'
                  : 'Förbered erbjudande',
            ),
          ),
      ],
    );
  }

  String _campaignScheduleErrorMessage(Object error) {
    return campaignScheduleErrorMessage(campaignErrorCode(error));
  }

  Future<String?> _firstCampaignOccurrenceReadinessBlock({
    required String specialOfferId,
  }) async {
    SpecialOfferExecutionState? currentOffer;
    try {
      currentOffer = await ref
          .read(studioRepositoryProvider)
          .fetchCurrentSpecialOfferExecutionState();
    } catch (_) {
      return 'Erbjudandets aktuella läge kunde inte kontrolleras. '
          'Ingen utskicksdag sparades. Försök igen.';
    }
    if (currentOffer == null || currentOffer.specialOfferId != specialOfferId) {
      return 'Erbjudandet finns inte längre. Ingen utskicksdag sparades.';
    }
    if (currentOffer.campaignReady) return null;
    final missingStep = specialOfferMissingStepForCampaign(currentOffer);
    return '${missingStep ?? 'Erbjudandets kampanjberedskap kunde inte bekräftas.'} '
        'Ingen utskicksdag sparades.';
  }

  String _campaignDraftEstablishmentErrorMessage(Object error) {
    return '${_campaignErrorMessage(error, wasUpdate: false)} '
        'Ingen utskicksdag sparades.';
  }

  String _campaignStartErrorMessage(Object error) {
    return switch (campaignErrorCode(error)) {
      'campaign_start_occurrence_count_invalid' =>
        'Välj minst en och högst 365 utskicksdagar innan du startar kampanjen.',
      'campaign_start_preview_required' => campaignPreviewRequiredMessage,
      'campaign_start_letter_missing' ||
      'campaign_start_letter_incomplete' ||
      'campaign_start_content_invalid' =>
        'Alla utskicksdagar måste ha ett komplett sparat brev innan '
            'kampanjen kan starta.',
      'campaign_start_schedule_stale' || 'campaign_start_content_stale' =>
        'Utkastet ändrades samtidigt. Kampanjen startades inte. Ladda om och '
            'kontrollera utskicksdagarna och breven.',
      'campaign_start_outside_window' =>
        'Kampanjen kan bara startas under sin valda tidsram.',
      'campaign_start_occurrence_window_elapsed' =>
        'Ett utskickstillfälle har passerat. Lägg till en ny utskicksdag, kopiera över brevet '
            'och ta sedan bort det gamla tillfället. Om kampanjen saknar ett aktuellt prov, skicka ett till dig själv.',
      'campaign_start_audience_unresolved' || 'campaign_start_audience_stale' =>
        'Målgruppen kunde inte frysas säkert. Kampanjen startades inte.',
      'campaign_not_draft' => 'Kampanjen är redan startad. Breven är låsta.',
      'campaign_offer_not_active' ||
      'campaign_offer_title_missing' ||
      'campaign_offer_image_missing_or_invalid' ||
      'campaign_offer_package_description_missing_or_invalid' ||
      'campaign_offer_commerce_stale' ||
      'campaign_offer_image_not_current' ||
      'campaign_offer_package_description_not_current' ||
      'campaign_offer_not_prepared' ||
      'campaign_offer_payment_not_ready' ||
      'campaign_offer_not_sellable' => _campaignErrorMessage(
        error,
        wasUpdate: true,
      ),
      _ => 'Kampanjen kunde inte startas. Den ligger kvar som utkast.',
    };
  }

  Future<bool> _saveSelectedOccurrenceLetter(
    BuildContext context, {
    required CampaignPanelController controller,
  }) async {
    final campaignId = controller.campaignId;
    final selected = controller.selectedLetter;
    if (!controller.occurrenceLetterDirty) return true;
    if (campaignId == null || selected == null || selected.etag.isEmpty) {
      return false;
    }
    final validation = controller.validateLetter();
    if (validation != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('$validation Du är kvar på samma utskicksdag.')),
      );
      return false;
    }
    try {
      final updated = await ref
          .read(offerCampaignRepositoryProvider)
          .updateOccurrenceLetter(
            campaignId: campaignId,
            occurrenceId: selected.occurrenceId,
            etag: selected.etag,
            letter: controller.currentLetterDraft(),
          );
      if (updated == null || !mounted || !context.mounted) return false;
      controller.applyOccurrenceLetter(updated);
      setState(() {
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
      });
      return true;
    } catch (error) {
      if (mounted && context.mounted) {
        final correction = _showCampaignCopyError(error, controller);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              correction ??
                  'Brevet kunde inte sparas. Du är kvar på samma utskicksdag.',
            ),
          ),
        );
      }
      return false;
    }
  }

  String? _showCampaignCopyError(
    Object error,
    CampaignPanelController controller, {
    List<CampaignOccurrenceLetter> letters = const [],
  }) {
    final feedback = campaignCopyError(error);
    if (feedback == null) return null;
    final grouped = <String, List<CampaignCopyIssue>>{};
    for (final issue in feedback.issues) {
      final id = issue.occurrenceId ?? controller.selectedLetter?.occurrenceId;
      if (id != null) (grouped[id] ??= []).add(issue);
    }
    final first = letters
        .where((letter) => grouped.containsKey(letter.occurrenceId))
        .firstOrNull;
    final message = grouped.isEmpty
        ? [
            feedback.message,
            ...feedback.issues.map(describeCampaignCopyIssue),
          ].join('\n')
        : feedback.message;
    setState(() {
      if (first != null) controller.applyOccurrenceLetter(first);
      controller.copyIssuesByOccurrence.addAll(grouped);
      _campaignPreviewSentTo = null;
      _campaignPreviewError = message;
    });
    return message;
  }

  Future<void> _selectCampaignOccurrence(
    BuildContext context, {
    required String occurrenceId,
  }) async {
    final controller = _campaignController;
    final campaignId = controller?.campaignId;
    if (controller == null || campaignId == null || _campaignOccurrenceBusy) {
      return;
    }
    if (controller.selectedLetter?.occurrenceId == occurrenceId) return;
    setState(() => _campaignOccurrenceBusy = true);
    final saved = await _saveSelectedOccurrenceLetter(
      context,
      controller: controller,
    );
    if (!saved || !mounted || !context.mounted) {
      if (mounted) setState(() => _campaignOccurrenceBusy = false);
      return;
    }
    try {
      final letter = await ref
          .read(offerCampaignRepositoryProvider)
          .getOccurrenceLetter(
            campaignId: campaignId,
            occurrenceId: occurrenceId,
          );
      if (letter == null) throw StateError('occurrence_letter_missing');
      if (!mounted || !context.mounted) return;
      setState(() {
        controller.applyOccurrenceLetter(letter);
        _campaignOccurrenceBusy = false;
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
      });
    } catch (_) {
      if (!mounted || !context.mounted) return;
      setState(() => _campaignOccurrenceBusy = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Brevet för den valda utskicksdagen kunde inte hämtas. Försök igen.',
          ),
        ),
      );
    }
  }

  Future<void> _loadOccurrenceCampaign(
    BuildContext context, {
    required String campaignId,
    required String loadKey,
  }) async {
    final controller = _campaignController;
    if (controller == null || _campaignOccurrenceBusy) return;
    setState(() => _campaignOccurrenceBusy = true);
    try {
      final repo = ref.read(offerCampaignRepositoryProvider);
      final schedule = await repo.getSchedule(campaignId);
      if (!mounted || _campaignControllerKey != loadKey) return;
      controller.applySchedule(schedule);
      if (schedule.items.isNotEmpty && !controller.pendingLegacyPromotion) {
        final firstId = schedule.items.first.id;
        final letter = firstId == null
            ? null
            : await repo.getOccurrenceLetter(
                campaignId: campaignId,
                occurrenceId: firstId,
              );
        if (!mounted || _campaignControllerKey != loadKey) return;
        if (letter != null) controller.applyOccurrenceLetter(letter);
      }
      setState(() => _campaignOccurrenceBusy = false);
    } catch (_) {
      if (!mounted || _campaignControllerKey != loadKey) return;
      setState(() => _campaignOccurrenceBusy = false);
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Utskicksdagarna kunde inte hämtas. Försök igen.'),
          ),
        );
      }
    }
  }

  Future<void> _loadCancelledCampaignHistory({
    required String campaignId,
    required String loadKey,
  }) async {
    try {
      final schedule = await ref
          .read(offerCampaignRepositoryProvider)
          .getSchedule(campaignId);
      if (!mounted || _cancelledCampaignHistoryKey != loadKey) return;
      setState(() {
        _cancelledCampaignHistorySchedule = schedule;
        _cancelledCampaignHistoryLoading = false;
      });
    } catch (_) {
      if (!mounted || _cancelledCampaignHistoryKey != loadKey) return;
      setState(() => _cancelledCampaignHistoryLoading = false);
    }
  }

  Future<void> _replaceCampaignSchedule(
    BuildContext context, {
    required SpecialOfferExecutionState offer,
    required List<CampaignOccurrence> occurrences,
  }) async {
    if (_campaignOccurrenceBusy || _campaignGenerationInFlight) return;
    final controller = _campaignController;
    if (controller == null) return;
    final validation = controller.validate();
    if (validation != null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(validation)));
      return;
    }
    setState(() => _campaignOccurrenceBusy = true);
    if (!await _saveSelectedOccurrenceLetter(context, controller: controller)) {
      if (mounted) setState(() => _campaignOccurrenceBusy = false);
      return;
    }
    if (controller.campaignId == null) {
      final readinessBlock = await _firstCampaignOccurrenceReadinessBlock(
        specialOfferId: offer.specialOfferId,
      );
      if (readinessBlock != null) {
        if (!mounted || !context.mounted) return;
        setState(() => _campaignOccurrenceBusy = false);
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(readinessBlock)));
        return;
      }
    }
    final draft = controller.toDraft();
    if (draft == null) {
      if (mounted) setState(() => _campaignOccurrenceBusy = false);
      return;
    }
    OfferCampaign? persisted;
    try {
      persisted = await _persistCampaignDraft(
        specialOfferId: offer.specialOfferId,
        draft: draft,
        existingCampaignId: controller.campaignId,
      );
      if (persisted == null) throw StateError('campaign_response_invalid');
    } catch (error) {
      if (!mounted || !context.mounted) return;
      setState(() => _campaignOccurrenceBusy = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_campaignDraftEstablishmentErrorMessage(error))),
      );
      return;
    }
    controller.campaignId = persisted.id;
    try {
      final repo = ref.read(offerCampaignRepositoryProvider);
      final saved = await repo.replaceSchedule(
        campaignId: persisted.id,
        expectedRevision: controller.scheduleRevision,
        occurrences: occurrences,
      );
      controller.applySchedule(saved);

      List<CampaignOccurrenceLetter>? promoted;
      if (controller.pendingLegacyPromotion && saved.items.isNotEmpty) {
        final hash = saved.scheduleHash;
        if (hash == null || hash.isEmpty) {
          throw StateError('campaign_schedule_hash_missing');
        }
        promoted = await repo.promoteLegacyDraft(
          campaignId: persisted.id,
          expectedScheduleRevision: saved.revision,
          expectedScheduleHash: hash,
        );
        controller.pendingLegacyPromotion = false;
      }

      final previousId = controller.selectedLetter?.occurrenceId;
      final target = saved.items.cast<CampaignOccurrence?>().firstWhere(
        (item) => item?.id == previousId,
        orElse: () => saved.items.isEmpty ? null : saved.items.first,
      );
      CampaignOccurrenceLetter? targetLetter;
      final targetId = target?.id;
      if (targetId != null) {
        for (final item in promoted ?? const <CampaignOccurrenceLetter>[]) {
          if (item.occurrenceId == targetId) targetLetter = item;
        }
        targetLetter ??= await repo.getOccurrenceLetter(
          campaignId: persisted.id,
          occurrenceId: targetId,
        );
      }
      if (!mounted || !context.mounted) return;
      setState(() {
        if (targetLetter != null) {
          controller.applyOccurrenceLetter(targetLetter);
        } else {
          controller.selectedLetter = null;
          controller.occurrenceLetterDirty = false;
        }
        _campaignOccurrenceBusy = false;
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
      });
    } catch (error) {
      if (!mounted || !context.mounted) return;
      setState(() => _campaignOccurrenceBusy = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_campaignScheduleErrorMessage(error))),
      );
    }
  }

  Future<void> _generateCampaignLetters(
    BuildContext context, {
    required SpecialOfferExecutionState offer,
  }) async {
    if (_campaignGenerationInFlight || _campaignOccurrenceBusy) return;
    final controller = _campaignController;
    if (controller == null) return;
    if (controller.occurrences.isEmpty) {
      setState(() {
        _campaignGenerationMessage =
            'Välj minst ett utskickstillfälle innan du genererar kampanjen.';
      });
      return;
    }
    if (controller.campaignId == null || controller.scheduleHash == null) {
      await _replaceCampaignSchedule(
        context,
        offer: offer,
        occurrences: controller.occurrences,
      );
    }
    final campaignId = controller.campaignId;
    if (campaignId == null || controller.scheduleHash == null) return;
    if (!context.mounted) return;
    setState(() {
      _campaignGenerationInFlight = true;
      _campaignGenerationMessage = 'Kampanjen genereras…';
    });
    try {
      if (!await _saveSelectedOccurrenceLetter(
        context,
        controller: controller,
      )) {
        if (mounted) {
          setState(() {
            _campaignGenerationInFlight = false;
            _campaignGenerationMessage = null;
          });
        }
        return;
      }
      final repo = ref.read(offerCampaignRepositoryProvider);
      var letters = await repo.listOccurrenceLetters(campaignId);
      if (letters.any((item) => item.provenance == 'generated')) {
        if (!context.mounted) return;
        final confirmed = await showDialog<bool>(
          context: context,
          builder: (dialogContext) => AlertDialog(
            title: const Text('Ersätt genererade brev?'),
            content: const Text(
              'Endast oförändrade genererade brev ersätts. Manuella eller '
              'redigerade brev lämnas orörda.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(false),
                child: const Text('Avbryt'),
              ),
              FilledButton(
                onPressed: () => Navigator.of(dialogContext).pop(true),
                child: const Text('Generera igen'),
              ),
            ],
          ),
        );
        if (confirmed != true) {
          if (mounted) {
            setState(() {
              _campaignGenerationInFlight = false;
              _campaignGenerationMessage = null;
            });
          }
          return;
        }
      }
      var result = await repo.requestGeneration(
        campaignId: campaignId,
        requestId: const Uuid().v4(),
        schedule: CampaignSchedule(
          campaignId: campaignId,
          revision: controller.scheduleRevision,
          scheduleHash: controller.scheduleHash,
          items: controller.occurrences,
        ),
        targets: letters,
      );
      for (
        var attempt = 0;
        attempt < 240 && {'accepted', 'running'}.contains(result.status);
        attempt += 1
      ) {
        await Future<void>.delayed(const Duration(milliseconds: 500));
        result = await repo.getGeneration(
          campaignId: campaignId,
          generationId: result.generationId,
        );
      }
      letters = await repo.listOccurrenceLetters(campaignId);
      final selectedId = controller.selectedLetter?.occurrenceId;
      CampaignOccurrenceLetter? selected;
      for (final letter in letters) {
        if (letter.occurrenceId == selectedId) selected = letter;
      }
      if (!mounted || !context.mounted) return;
      setState(() {
        if (selected != null) controller.applyOccurrenceLetter(selected);
        _campaignGenerationInFlight = false;
        _campaignGenerationMessage = campaignGenerationMessage(result);
      });
    } catch (_) {
      if (!mounted || !context.mounted) return;
      setState(() {
        _campaignGenerationInFlight = false;
        _campaignGenerationMessage =
            'Resultatet av genereringen kunde inte hämtas. Öppna kampanjen igen och kontrollera vilka brev som har sparats.';
      });
    }
  }

  Widget _buildSpecialOfferCampaignSection({
    required BuildContext context,
    required ThemeData theme,
    required SpecialOfferExecutionState offer,
  }) {
    if (offer.lifecycleStatus == 'archived') return const SizedBox.shrink();

    final campaignsAsync = ref.watch(offerCampaignsProvider);
    OfferCampaign? cancelledCampaign;
    OfferCampaign? activeCampaign;
    final campaign = campaignsAsync.maybeWhen(
      data: (items) {
        for (final candidate in items) {
          if (candidate.specialOfferId != offer.specialOfferId) continue;
          if (candidate.isCancelled) {
            cancelledCampaign ??= candidate;
          } else {
            activeCampaign ??= candidate;
          }
        }
        return activeCampaign;
      },
      orElse: () => null,
    );
    final mode = campaignsAsync.hasValue
        ? CampaignPanelMode.fromCampaign(campaign)
        : CampaignPanelMode.unknown;

    if (campaignsAsync.hasValue &&
        campaign == null &&
        !offer.campaignEligible) {
      return _buildCampaignLockedPlace(theme: theme, offer: offer);
    }

    final key =
        '${offer.specialOfferId}:${campaign?.id ?? 'none'}'
        ':${campaignsAsync.hasValue}';
    if (_campaignControllerKey != key) {
      _campaignController?.dispose();
      _campaignController = campaign == null
          ? CampaignPanelController()
          : CampaignPanelController.fromCampaign(campaign);
      _campaignControllerKey = key;
      _campaignPreviewSentTo = null;
      _campaignPreviewError = null;
      _campaignGenerationMessage = null;
      _campaignOccurrenceLoadKey = null;
    }
    final controller = _campaignController!;
    if (campaign != null &&
        controller.usesOccurrenceContent &&
        _campaignOccurrenceLoadKey != key) {
      _campaignOccurrenceLoadKey = key;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          _loadOccurrenceCampaign(
            context,
            campaignId: campaign.id,
            loadKey: key,
          );
        }
      });
    }
    final panelMode =
        mode == CampaignPanelMode.none && controller.campaignId != null
        ? CampaignPanelMode.draft
        : mode;

    final historyCampaign = cancelledCampaign;
    final cancelledHistoryKey = historyCampaign == null
        ? null
        : '${offer.specialOfferId}:${historyCampaign.id}';
    if (_cancelledCampaignHistoryKey != cancelledHistoryKey) {
      _cancelledCampaignHistoryKey = cancelledHistoryKey;
      _cancelledCampaignHistorySchedule = null;
      _cancelledCampaignHistoryLoading = historyCampaign != null;
      if (historyCampaign != null) {
        final historyCampaignId = historyCampaign.id;
        final historyLoadKey = cancelledHistoryKey!;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) {
            _loadCancelledCampaignHistory(
              campaignId: historyCampaignId,
              loadKey: historyLoadKey,
            );
          }
        });
      }
    }

    return Column(
      key: const ValueKey('special-offer-campaign-section'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        OfferCampaignPanel(
          controller: controller,
          mode: panelMode,
          previewInFlight: _campaignPreviewInFlight,
          discardInFlight: _campaignDiscardInFlight,
          cancelInFlight: _campaignCancelInFlight,
          previewSentTo: _campaignPreviewSentTo,
          previewError: _campaignPreviewError,
          occurrenceBusy: _campaignOccurrenceBusy,
          generationInFlight: _campaignGenerationInFlight,
          generationMessage: _campaignGenerationMessage,
          onScheduleReplace: !panelMode.isEditable
              ? null
              : (occurrences) => _replaceCampaignSchedule(
                  context,
                  offer: offer,
                  occurrences: occurrences,
                ),
          onSelectOccurrence:
              !controller.usesOccurrenceContent || controller.campaignId == null
              ? null
              : (occurrenceId) => _selectCampaignOccurrence(
                  context,
                  occurrenceId: occurrenceId,
                ),
          onGenerate: !panelMode.isEditable
              ? null
              : () => _generateCampaignLetters(context, offer: offer),
          onPreview: !panelMode.isEditable || !offer.campaignEligible
              ? null
              : () => _saveAndPreviewCampaignFromPanel(context, offer: offer),
          onDiscard:
              panelMode == CampaignPanelMode.draft &&
                  controller.campaignId != null
              ? () => _confirmAndDiscardCampaignDraft(
                  context,
                  campaignId: controller.campaignId!,
                )
              : null,
          onCancel:
              panelMode == CampaignPanelMode.running &&
                  controller.campaignId != null &&
                  controller.usesOccurrenceContent
              ? () => _confirmAndCancelActiveCampaign(
                  context,
                  campaignId: controller.campaignId!,
                )
              : null,
          onChanged: () => setState(() {}),
        ),
        if (panelMode.isEditable) ...[
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerLeft,
            child: GradientButton.icon(
              key: const ValueKey('campaign_save_and_review'),
              onPressed:
                  _campaignSaving ||
                      _campaignPreviewInFlight ||
                      _campaignDiscardInFlight ||
                      _campaignStartInFlight ||
                      _campaignGenerationInFlight ||
                      _specialOfferAction != null
                  ? null
                  : () => _saveCampaignFromPanel(context, offer: offer),
              icon: _campaignSaving
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.campaign_outlined),
              label: Text(
                _campaignSaving
                    ? 'Sparar kampanjen...'
                    : controller.usesOccurrenceContent
                    ? 'Spara utkastet'
                    : controller.campaignId == null
                    ? 'Spara kampanjen'
                    : 'Spara ändringarna',
              ),
            ),
          ),
          if (controller.usesOccurrenceContent &&
              panelMode == CampaignPanelMode.draft &&
              controller.campaignId != null) ...[
            const SizedBox(height: 10),
            Align(
              alignment: Alignment.centerLeft,
              child: OccurrenceCampaignStartButton(
                previewCurrent: controller.previewCurrent,
                busy: _campaignStartInFlight,
                onPressed:
                    !offer.campaignEligible ||
                        _campaignSaving ||
                        _campaignPreviewInFlight ||
                        _campaignDiscardInFlight ||
                        _campaignStartInFlight ||
                        _campaignGenerationInFlight ||
                        _campaignOccurrenceBusy ||
                        _specialOfferAction != null
                    ? null
                    : () => _startOccurrenceCampaign(context, offer: offer),
              ),
            ),
          ],
          if (panelMode.isEditable && !offer.campaignEligible) ...[
            const SizedBox(height: 10),
            Text(
              specialOfferMissingStepForCampaign(offer) ??
                  'Erbjudandets publika sida går inte att öppna.',
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
          ],
        ],
        if (historyCampaign != null) ...[
          const SizedBox(height: 12),
          CancelledCampaignHistoryCard(
            campaign: historyCampaign,
            schedule: _cancelledCampaignHistorySchedule,
            loading: _cancelledCampaignHistoryLoading,
          ),
        ],
      ],
    );
  }

  Widget _buildCampaignLockedPlace({
    required ThemeData theme,
    required SpecialOfferExecutionState offer,
  }) {
    final missing = specialOfferMissingStepForCampaign(offer);
    return Card(
      key: const ValueKey('special-offer-campaign-locked'),
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.lock_outline,
              size: 20,
              color: theme.colorScheme.outline,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Kampanj',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Kampanjen blir tillgänglig när erbjudandet är aktivt '
                    'och har en användbar bild, en paketbeskrivning och '
                    'synkroniserad betalning.',
                    style: theme.textTheme.bodySmall,
                  ),
                  if (missing != null) ...[
                    const SizedBox(height: 10),
                    Text(
                      missing,
                      key: const ValueKey('campaign_locked_reason'),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _saveAndPreviewCampaignFromPanel(
    BuildContext context, {
    required SpecialOfferExecutionState offer,
  }) async {
    if (_campaignPreviewInFlight || _campaignSaving) return;
    final controller = _campaignController;
    if (controller == null) return;
    if (controller.usesOccurrenceContent) {
      await _saveAndPreviewSelectedOccurrence(context, controller: controller);
      return;
    }
    final validationError = controller.validate();
    if (validationError != null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(validationError)));
      return;
    }
    final draft = controller.toDraft();
    if (draft == null) return;

    final wasUpdate = controller.campaignId != null;
    setState(() {
      _campaignPreviewInFlight = true;
      _campaignPreviewError = null;
    });

    OfferCampaign? savedCampaign;
    try {
      savedCampaign = await _persistCampaignDraft(
        specialOfferId: offer.specialOfferId,
        draft: draft,
        existingCampaignId: controller.campaignId,
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final message = _campaignErrorMessage(error, wasUpdate: wasUpdate);
      setState(() {
        _campaignPreviewInFlight = false;
        _campaignPreviewError = message;
      });
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
      return;
    }

    if (savedCampaign == null || !mounted || !context.mounted) {
      setState(() {
        _campaignPreviewInFlight = false;
        _campaignPreviewError = wasUpdate
            ? 'Kampanjens sparade svar kunde inte läsas. Provet skickades inte.'
            : 'Utkastets sparade svar kunde inte läsas. Provet skickades inte.';
      });
      return;
    }

    controller.campaignId = savedCampaign.id;
    controller.previewCurrent = savedCampaign.previewCurrent;

    try {
      final result = await ref
          .read(offerCampaignRepositoryProvider)
          .sendPreview(savedCampaign.id);
      if (!mounted || !context.mounted) return;
      controller.campaignId = result.campaign?.id ?? savedCampaign.id;
      controller.previewCurrent = result.campaign?.previewCurrent ?? false;
      setState(() {
        _campaignPreviewInFlight = false;
        _campaignPreviewSentTo = result.sentTo ?? 'din adress';
        _campaignPreviewError = null;
      });
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final message =
          _showCampaignCopyError(error, controller) ??
          campaignPreviewErrorMessage(
            campaignErrorCode(error),
            draftWasSaved: true,
          );
      setState(() {
        _campaignPreviewInFlight = false;
        _campaignPreviewError = message;
      });
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    }
  }

  Future<void> _saveAndPreviewSelectedOccurrence(
    BuildContext context, {
    required CampaignPanelController controller,
  }) async {
    final campaignId = controller.campaignId;
    final selected = controller.selectedLetter;
    if (campaignId == null || selected == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Välj en utskicksdag innan du skickar ett prov.'),
        ),
      );
      return;
    }
    setState(() {
      _campaignPreviewInFlight = true;
      _campaignPreviewError = null;
    });
    if (!await _saveSelectedOccurrenceLetter(context, controller: controller)) {
      if (mounted) setState(() => _campaignPreviewInFlight = false);
      return;
    }
    try {
      final result = await ref
          .read(offerCampaignRepositoryProvider)
          .sendOccurrencePreview(
            campaignId: campaignId,
            occurrenceId: selected.occurrenceId,
          );
      if (!mounted || !context.mounted) return;
      setState(() {
        if (result.letter != null) {
          controller.applyOccurrenceLetter(result.letter!);
        }
        _campaignPreviewInFlight = false;
        _campaignPreviewSentTo = result.sentTo ?? 'din adress';
        _campaignPreviewError = null;
      });
    } catch (error) {
      if (!mounted || !context.mounted) return;
      final message =
          _showCampaignCopyError(error, controller) ??
          campaignPreviewErrorMessage(
            campaignErrorCode(error),
            draftWasSaved: true,
          );
      setState(() {
        _campaignPreviewInFlight = false;
        _campaignPreviewError = message;
      });
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    }
  }

  Future<void> _confirmAndDiscardCampaignDraft(
    BuildContext context, {
    required String campaignId,
  }) async {
    if (_campaignDiscardInFlight || _campaignPreviewInFlight) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Kasta utkastet?'),
        content: const Text(
          'Kampanjen tas inte bort. Den behålls som kastad historik, och '
          'erbjudandet blir tillgängligt för en ny kampanj.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Behåll utkastet'),
          ),
          FilledButton(
            key: const ValueKey('campaign_discard_confirm'),
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Kasta utkastet'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || !context.mounted) return;

    setState(() => _campaignDiscardInFlight = true);
    try {
      final discarded = await ref
          .read(offerCampaignRepositoryProvider)
          .discardDraft(campaignId);
      if (discarded == null || !discarded.isCancelled) {
        throw StateError('campaign_discard_response_invalid');
      }
      if (!mounted || !context.mounted) return;
      setState(() {
        _campaignDiscardInFlight = false;
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
        _campaignControllerKey = null;
      });
      ref.invalidate(offerCampaignsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Utkastet är kastat men finns kvar som historik. Erbjudandet är '
            'nu tillgängligt för en ny kampanj.',
          ),
        ),
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      setState(() => _campaignDiscardInFlight = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_campaignDiscardErrorMessage(error))),
      );
    }
  }

  Future<void> _confirmAndCancelActiveCampaign(
    BuildContext context, {
    required String campaignId,
  }) async {
    if (_campaignCancelInFlight) return;
    final confirmed = await showActiveCampaignCancelDialog(context);
    if (!confirmed || !mounted || !context.mounted) return;

    setState(() => _campaignCancelInFlight = true);
    try {
      final cancelled = await ref
          .read(offerCampaignRepositoryProvider)
          .cancelActive(campaignId);
      if (cancelled == null || !cancelled.isCancelled) {
        throw StateError('campaign_cancel_response_invalid');
      }
      if (!mounted || !context.mounted) return;
      setState(() {
        _campaignCancelInFlight = false;
        _campaignControllerKey = null;
        _campaignOccurrenceLoadKey = null;
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
      });
      ref.invalidate(offerCampaignsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Kampanjen är avbruten och finns kvar som historik. Framtida '
            'brev har stoppats och erbjudandet är tillgängligt för en ny '
            'kampanj.',
          ),
        ),
      );
    } catch (error) {
      if (!mounted || !context.mounted) return;
      setState(() => _campaignCancelInFlight = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_campaignCancelErrorMessage(error))),
      );
    }
  }

  Future<void> _startOccurrenceCampaign(
    BuildContext context, {
    required SpecialOfferExecutionState offer,
  }) async {
    final controller = _campaignController;
    if (controller == null ||
        !controller.usesOccurrenceContent ||
        controller.campaignId == null ||
        _campaignStartInFlight ||
        _campaignOccurrenceBusy ||
        _campaignGenerationInFlight) {
      return;
    }
    final validation = controller.validate();
    if (validation != null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(validation)));
      return;
    }

    setState(() => _campaignStartInFlight = true);
    var letters = const <CampaignOccurrenceLetter>[];
    try {
      final draft = controller.toDraft();
      if (draft == null) return;
      final saved = await _persistCampaignDraft(
        specialOfferId: offer.specialOfferId,
        draft: draft,
        existingCampaignId: controller.campaignId,
      );
      if (saved == null) throw StateError('campaign_response_invalid');
      if (!mounted || !context.mounted) return;
      controller.campaignId = saved.id;
      final selectedSaved = await _saveSelectedOccurrenceLetter(
        context,
        controller: controller,
      );
      if (!selectedSaved || !mounted || !context.mounted) return;

      final repo = ref.read(offerCampaignRepositoryProvider);
      final schedule = await repo.getSchedule(saved.id);
      letters = await repo.listOccurrenceLetters(saved.id);
      if (schedule.scheduleHash == null ||
          schedule.items.isEmpty ||
          letters.length != schedule.items.length) {
        throw StateError('campaign_start_incomplete_projection');
      }
      if (!mounted || !context.mounted) return;
      for (final letter in letters) {
        controller.copyIssuesByOccurrence[letter.occurrenceId] =
            letter.copyIssues;
      }
      final invalid = letters
          .where((letter) => letter.copyIssues.isNotEmpty)
          .firstOrNull;
      if (invalid != null) {
        setState(() {
          controller.applyOccurrenceLetter(invalid);
          _campaignPreviewSentTo = null;
          _campaignPreviewError = null;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Rätta texten på de markerade utskicksdagarna. Det första brevet är öppet.',
            ),
          ),
        );
        return;
      }
      final confirmed = await showOccurrenceCampaignStartDialog(
        context,
        currentPreviewCount: letters
            .where((item) => item.previewCurrent)
            .length,
        totalLetterCount: letters.length,
      );
      if (!confirmed || !mounted || !context.mounted) return;

      final result = await repo.startOccurrenceCampaign(
        campaignId: saved.id,
        schedule: schedule,
        letters: letters,
      );
      if (result.lifecycleStatus != 'sending' ||
          result.campaignId != saved.id ||
          result.contentFreezeHash.isEmpty) {
        throw StateError('campaign_start_response_invalid');
      }
      if (!mounted || !context.mounted) return;
      setState(() {
        _campaignControllerKey = null;
        _campaignOccurrenceLoadKey = null;
        _campaignPreviewSentTo = null;
        _campaignPreviewError = null;
      });
      ref.invalidate(offerCampaignsProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Kampanjen är startad. Breven är låsta.')),
      );
    } catch (error) {
      if (mounted && context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              _showCampaignCopyError(error, controller, letters: letters) ??
                  _campaignStartErrorMessage(error),
            ),
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _campaignStartInFlight = false);
    }
  }

  Future<void> _saveCampaignFromPanel(
    BuildContext context, {
    required SpecialOfferExecutionState offer,
  }) async {
    final controller = _campaignController;
    if (controller == null) return;
    final error = controller.validate();
    if (error != null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(error)));
      return;
    }
    final draft = controller.toDraft();
    if (draft == null) return;

    if (controller.usesOccurrenceContent) {
      setState(() => _campaignSaving = true);
      try {
        final saved = await _persistCampaignDraft(
          specialOfferId: offer.specialOfferId,
          draft: draft,
          existingCampaignId: controller.campaignId,
        );
        if (saved == null) throw StateError('campaign_response_invalid');
        controller.campaignId = saved.id;
        if (!context.mounted) return;
        final letterSaved = await _saveSelectedOccurrenceLetter(
          context,
          controller: controller,
        );
        if (!letterSaved || !mounted || !context.mounted) return;
        final needsCorrection =
            controller.selectedLetter?.copyIssues.isNotEmpty ?? false;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              needsCorrection
                  ? 'Utkastet är sparat. Rätta de markerade uppgifterna i brevet före utskicket.'
                  : 'Kampanjutkastet är sparat.',
            ),
          ),
        );
      } catch (error) {
        if (mounted && context.mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(
                _campaignErrorMessage(
                  error,
                  wasUpdate: controller.campaignId != null,
                ),
              ),
            ),
          );
        }
      } finally {
        if (mounted) setState(() => _campaignSaving = false);
      }
      return;
    }

    setState(() => _campaignSaving = true);
    try {
      final letterImageUrl = offer.letterImageUrl?.trim();
      await _saveAndOfferToSendCampaign(
        context,
        specialOfferId: offer.specialOfferId,
        draft: draft,
        existingCampaignId: controller.campaignId,
        heroImage: letterImageUrl != null && letterImageUrl.isNotEmpty
            ? NetworkImage(letterImageUrl)
            : null,
      );
    } finally {
      if (mounted) {
        setState(() {
          _campaignSaving = false;
          _campaignControllerKey = null;
        });
      }
    }
  }

  Widget _buildSpecialOfferCompactSurface(
    BuildContext context, {
    required ThemeData theme,
    required SpecialOfferExecutionState offer,
    required IconData statusIcon,
    required String statusLabel,
  }) {
    final productTitle = offer.productTitle;
    final summary = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (productTitle != null && productTitle.isNotEmpty)
          Text(
            productTitle,
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          )
        else
          Text(
            'Rubrik saknas.',
            style: theme.textTheme.titleMedium?.copyWith(
              color: theme.colorScheme.error,
              fontWeight: FontWeight.w800,
            ),
          ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            _CourseBadge(
              icon: Icons.sell_outlined,
              label: offer.formattedPrice,
            ),
            _CourseBadge(icon: statusIcon, label: statusLabel),
            _CourseBadge(
              icon: offer.imageCurrent
                  ? Icons.image_outlined
                  : Icons.update_outlined,
              label: offer.imageCurrent
                  ? 'bild aktuell'
                  : 'bild behöver uppdateras',
            ),
            _CourseBadge(
              icon: offer.productDescriptionReady
                  ? Icons.auto_stories_outlined
                  : Icons.pending_actions_outlined,
              label: offer.productDescriptionReady
                  ? 'paketbeskrivning aktuell'
                  : 'paketbeskrivning behöver uppdateras',
            ),
          ],
        ),
        const SizedBox(height: 12),
        TextButton.icon(
          key: const ValueKey('special-offer-expand-button'),
          onPressed: () => setState(() => _specialOfferExpanded = true),
          icon: const Icon(Icons.open_in_full_outlined),
          label: const Text('Visa stor vy'),
        ),
      ],
    );

    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < 560) {
          return Column(
            key: const ValueKey('special-offer-compact-surface'),
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: 132,
                child: _buildSpecialOfferImageFrame(
                  context,
                  theme: theme,
                  offer: offer,
                  compact: true,
                ),
              ),
              const SizedBox(height: 14),
              summary,
            ],
          );
        }

        return Row(
          key: const ValueKey('special-offer-compact-surface'),
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SizedBox(
              width: 112,
              child: _buildSpecialOfferImageFrame(
                context,
                theme: theme,
                offer: offer,
                compact: true,
              ),
            ),
            const SizedBox(width: 18),
            Expanded(child: summary),
          ],
        );
      },
    );
  }

  Widget _buildSpecialOfferExpandedSurface(
    BuildContext context, {
    required ThemeData theme,
    required List<CourseStudio> courses,
    required SpecialOfferExecutionState offer,
    required bool canOpenOfferEditor,
    required IconData statusIcon,
    required String statusLabel,
    required bool generatingImage,
    required bool regeneratingImage,

    required bool preparingOffer,
    required bool activatingOffer,
    required bool archivingOffer,
    required bool creatingShareLink,
  }) {
    final details = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            key: const ValueKey('special-offer-collapse-button'),
            onPressed: () => setState(() => _specialOfferExpanded = false),
            icon: const Icon(Icons.close_fullscreen_outlined),
            label: const Text('Visa kompakt'),
          ),
        ),
        _buildSpecialOfferProductFields(
          context,
          theme: theme,
          offer: offer,
          includeDescription: true,
        ),
        if (offer.educationFacts case final facts?) ...[
          const SizedBox(height: 12),
          Text(facts.educationText),
          Text(facts.existingMemberText),
          Text(facts.newMemberText),
          const SizedBox(height: 12),
        ],
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: _specialOfferBadges(
            offer: offer,
            statusIcon: statusIcon,
            statusLabel: statusLabel,
          ),
        ),
        if (offer.commerceStatus != null) ...[
          const SizedBox(height: 10),
          Text(
            _specialOfferStatusText(offer),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ],
        const SizedBox(height: 16),
        _buildSpecialOfferActions(
          context,
          courses: courses,
          offer: offer,
          canOpenOfferEditor: canOpenOfferEditor,
          generatingImage: generatingImage,
          regeneratingImage: regeneratingImage,
          preparingOffer: preparingOffer,
          activatingOffer: activatingOffer,
          archivingOffer: archivingOffer,
          creatingShareLink: creatingShareLink,
        ),
      ],
    );

    final campaignSection = _buildSpecialOfferCampaignSection(
      context: context,
      theme: theme,
      offer: offer,
    );

    return LayoutBuilder(
      builder: (context, constraints) {
        final image = _buildSpecialOfferImageFrame(
          context,
          theme: theme,
          offer: offer,
          compact: false,
        );

        if (constraints.maxWidth < 760) {
          return Column(
            key: const ValueKey('special-offer-expanded-surface'),
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 560),
                child: image,
              ),
              const SizedBox(height: 18),
              details,
              const SizedBox(height: 24),
              campaignSection,
            ],
          );
        }

        return Column(
          key: const ValueKey('special-offer-expanded-surface'),
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(flex: 6, child: image),
                const SizedBox(width: 24),
                Expanded(flex: 5, child: details),
              ],
            ),
            const SizedBox(height: 24),
            campaignSection,
          ],
        );
      },
    );
  }

  Widget _buildDirectAccessGrantCard({
    required BuildContext context,
    required ThemeData theme,
    required AsyncValue<List<CourseStudio>> coursesAsync,
    required AsyncValue<List<CourseFamilyStudio>> familiesAsync,
  }) {
    return StudioCollapsibleCard(
      key: const ValueKey<String>('direct_access_grant_card'),
      collapsedByDefault: true,
      toggleButtonKey: const ValueKey<String>('direct_access_grant_toggle'),
      title: 'Ge tillgång till medlem',
      subtitle:
          'Direkt tillgång för befintliga medlemmar, separat från inbjudningar.',
      statusText: 'Medlemskap och enskilda kurser',
      borderColor: Colors.white.withValues(alpha: 0.15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TextFormField(
            key: const ValueKey<String>('direct_access_email_field'),
            controller: _directAccessEmailCtrl,
            enabled: !_sendingDirectAccessGrant,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(
              labelText: 'Medlemmens e-post',
              hintText: 'demo-03ab67d@example.invalid',
            ),
          ),
          const SizedBox(height: 12),
          SwitchListTile(
            key: const ValueKey<String>('direct_access_membership_toggle'),
            contentPadding: EdgeInsets.zero,
            title: const Text('Ge medlemskap'),
            value: _directAccessGrantMembership,
            onChanged: _sendingDirectAccessGrant
                ? null
                : (value) {
                    setState(() => _directAccessGrantMembership = value);
                  },
          ),
          if (_directAccessGrantMembership) ...[
            const SizedBox(height: 8),
            Text(
              'Medlemslängd',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            ListenableBuilder(
              listenable: _directAccessCustomDurationCtrl,
              builder: (context, _) {
                final customDurationEmpty = _directAccessCustomDurationCtrl.text
                    .trim()
                    .isEmpty;
                return Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final days in _directAccessDurationPresets)
                      ChoiceChip(
                        key: ValueKey<String>(
                          'direct_access_duration_preset_$days',
                        ),
                        label: Text('$days dagar'),
                        selected:
                            customDurationEmpty &&
                            _directAccessDurationPresetDays == days,
                        onSelected: _sendingDirectAccessGrant
                            ? null
                            : (selected) {
                                if (!selected) return;
                                setState(() {
                                  _directAccessDurationPresetDays = days;
                                  _directAccessCustomDurationCtrl.clear();
                                });
                              },
                      ),
                  ],
                );
              },
            ),
            const SizedBox(height: 12),
            TextFormField(
              key: const ValueKey<String>(
                'direct_access_custom_duration_field',
              ),
              controller: _directAccessCustomDurationCtrl,
              enabled: !_sendingDirectAccessGrant,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Anpassade dagar',
                hintText: 'Ex. 45',
              ),
            ),
          ],
          const SizedBox(height: 16),
          _buildDirectAccessCourseSelection(
            theme: theme,
            coursesAsync: coursesAsync,
            enabled: !_sendingDirectAccessGrant,
          ),
          const SizedBox(height: 16),
          ExpansionTile(
            key: const ValueKey<String>('direct_access_family_legacy_section'),
            tilePadding: EdgeInsets.zero,
            childrenPadding: EdgeInsets.zero,
            title: const Text('Tillgång via kursgrupper'),
            subtitle: const Text(
              'Ger tillgång till alla betalkurser i valda kursgrupper.',
            ),
            children: [
              _buildDirectAccessFamilySelection(
                theme: theme,
                coursesAsync: coursesAsync,
                familiesAsync: familiesAsync,
                enabled: !_sendingDirectAccessGrant,
              ),
            ],
          ),
          const SizedBox(height: 16),
          TextFormField(
            key: const ValueKey<String>('direct_access_reason_field'),
            controller: _directAccessReasonCtrl,
            enabled: !_sendingDirectAccessGrant,
            decoration: const InputDecoration(
              labelText: 'Orsak',
              hintText: 'Till exempel rätta en tidigare tilldelning',
            ),
          ),
          const SizedBox(height: 12),
          TextFormField(
            key: const ValueKey<String>('direct_access_note_field'),
            controller: _directAccessNoteCtrl,
            enabled: !_sendingDirectAccessGrant,
            minLines: 2,
            maxLines: 4,
            decoration: const InputDecoration(
              labelText: 'Anteckning',
              hintText: 'Valfri anteckning för din egen uppföljning',
            ),
          ),
          const SizedBox(height: 16),
          ListenableBuilder(
            listenable: _directAccessSubmitListenable,
            builder: (context, _) {
              return GradientButton(
                key: const ValueKey<String>('direct_access_submit_button'),
                onPressed: _directAccessCanSubmit
                    ? () => _submitDirectAccessGrant(
                        context,
                        courses:
                            coursesAsync.valueOrNull ?? const <CourseStudio>[],
                        families:
                            familiesAsync.valueOrNull ??
                            const <CourseFamilyStudio>[],
                      )
                    : null,
                child: _sendingDirectAccessGrant
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Text('Ge tillgång'),
              );
            },
          ),
          if (_directAccessSuccess != null) ...[
            const SizedBox(height: 16),
            _buildDirectAccessSuccessSummary(theme, _directAccessSuccess!),
          ],
        ],
      ),
    );
  }

  Widget _buildDirectAccessFamilySelection({
    required ThemeData theme,
    required AsyncValue<List<CourseStudio>> coursesAsync,
    required AsyncValue<List<CourseFamilyStudio>> familiesAsync,
    required bool enabled,
  }) {
    return coursesAsync.when(
      loading: () => Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        runSpacing: 8,
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          Text('Kursfamiljer laddas...', style: theme.textTheme.bodyMedium),
        ],
      ),
      error: (_, _) => Text(
        'Kursfamiljerna kunde inte valideras.',
        style: theme.textTheme.bodyMedium?.copyWith(
          color: theme.colorScheme.error,
        ),
      ),
      data: (courses) {
        return familiesAsync.when(
          loading: () => Wrap(
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 8,
            children: [
              const SizedBox(
                width: 18,
                height: 18,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
              Text('Kursfamiljer laddas...', style: theme.textTheme.bodyMedium),
            ],
          ),
          error: (_, _) => Text(
            'Kursfamiljerna kunde inte laddas.',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
          data: (families) {
            if (families.isEmpty) {
              return Text(
                'Du har inga kursfamiljer ännu.',
                style: theme.textTheme.bodyMedium,
              );
            }
            final eligibleFamilyIds = _directAccessEligibleFamilyIds(
              families: families,
              courses: courses,
            );
            return Opacity(
              opacity: enabled ? 1 : 0.55,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Kursfamiljer',
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                  for (final family in families)
                    Builder(
                      builder: (context) {
                        final familyId = family.id.trim();
                        final isEligible = eligibleFamilyIds.contains(familyId);
                        return CheckboxListTile(
                          key: ValueKey<String>(
                            'direct_access_family_$familyId',
                          ),
                          value: _selectedDirectAccessFamilyIds.contains(
                            familyId,
                          ),
                          onChanged:
                              enabled &&
                                  isEligible &&
                                  !_sendingDirectAccessGrant
                              ? (selected) => _setDirectAccessFamilySelected(
                                  family.id,
                                  selected ?? false,
                                )
                              : null,
                          title: Text(family.name),
                          subtitle: Text(
                            isEligible
                                ? family.courseCount == 1
                                      ? '1 kurs'
                                      : '${family.courseCount} kurser'
                                : 'Kan bara väljas när hela familjen består av betalkurser.',
                          ),
                          controlAffinity: ListTileControlAffinity.leading,
                          contentPadding: EdgeInsets.zero,
                          dense: true,
                        );
                      },
                    ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildDirectAccessCourseSelection({
    required ThemeData theme,
    required AsyncValue<List<CourseStudio>> coursesAsync,
    required bool enabled,
  }) {
    return coursesAsync.when(
      loading: () => Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        runSpacing: 8,
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          Text('Kurser laddas...', style: theme.textTheme.bodyMedium),
        ],
      ),
      error: (_, _) => Text(
        'Kurserna kunde inte laddas.',
        style: theme.textTheme.bodyMedium?.copyWith(
          color: theme.colorScheme.error,
        ),
      ),
      data: (courses) {
        final grantCourses = _purchaseCourseGrantCandidates(courses);
        if (grantCourses.isEmpty) {
          return Text(
            'Du har inga betalkurser att ge direkt tillgång till ännu.',
            style: theme.textTheme.bodyMedium,
          );
        }

        return Opacity(
          opacity: enabled ? 1 : 0.55,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Enskilda kurser',
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              for (final course in grantCourses)
                CheckboxListTile(
                  key: ValueKey<String>(
                    'direct_access_course_${course.id.trim()}',
                  ),
                  value: _selectedDirectAccessCourseIds.contains(
                    course.id.trim(),
                  ),
                  onChanged: enabled && !_sendingDirectAccessGrant
                      ? (selected) => _setDirectAccessCourseSelected(
                          course.id,
                          selected ?? false,
                        )
                      : null,
                  title: Text(course.title),
                  subtitle: Text(_coursePositionLabel(course)),
                  controlAffinity: ListTileControlAffinity.leading,
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildDirectAccessSuccessSummary(
    ThemeData theme,
    DirectAccessGrantResponse response,
  ) {
    final memberEmail = response.targetEmail ?? response.targetUserId;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: theme.colorScheme.primary.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: theme.colorScheme.primary.withValues(alpha: 0.28),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(
                  Icons.check_circle_outline,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    response.isIdempotentReplay
                        ? 'Samma begäran har redan behandlats. Ingen dubbel tillgång skapades.'
                        : 'Tillgången har lagts till.',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text('Medlem: $memberEmail', style: theme.textTheme.bodyMedium),
            const SizedBox(height: 8),
            Text(
              _directAccessMembershipResultLabel(response.membershipResult),
              style: theme.textTheme.bodyMedium,
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                _CourseBadge(
                  icon: Icons.add_task_outlined,
                  label:
                      '${response.createdEnrollments.length} nya kursåtkomster',
                ),
                _CourseBadge(
                  icon: Icons.verified_outlined,
                  label: '${response.existingEnrollments.length} fanns redan',
                ),
                _CourseBadge(
                  icon: Icons.route_outlined,
                  label: '${response.expandedCourses.length} kurser totalt',
                ),
              ],
            ),
            const SizedBox(height: 8),
            ExpansionTile(
              key: const ValueKey<String>('direct_access_success_details'),
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: const Text('Referenser för uppföljning'),
              children: [
                Align(
                  alignment: Alignment.centerLeft,
                  child: SelectableText(
                    'Tilldelningsreferens: ${response.requestId}',
                  ),
                ),
                const SizedBox(height: 4),
                Align(
                  alignment: Alignment.centerLeft,
                  child: SelectableText(
                    'Uppföljningsreferens: ${response.auditEventId}',
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  String _directAccessMembershipResultLabel(
    DirectAccessGrantMembershipResult result,
  ) {
    final expiresAt = result.expiresAt == null
        ? null
        : _formatDirectAccessDate(result.expiresAt!);
    switch (result.status) {
      case 'created':
        return expiresAt == null
            ? 'Medlemskap skapades.'
            : 'Medlemskap skapades till $expiresAt.';
      case 'reactivated':
        return expiresAt == null
            ? 'Medlemskap återaktiverades.'
            : 'Medlemskap återaktiverades till $expiresAt.';
      case 'noop_active':
        return 'Medlemmen hade redan aktivt medlemskap.';
      case 'not_requested':
        return 'Inget medlemskap valdes.';
    }
    return 'Medlemskapet kunde inte bekräftas. Ladda om sidan och kontrollera tillgången.';
  }

  String _formatDirectAccessDate(DateTime value) {
    final local = value.toLocal();
    String twoDigits(int number) => number.toString().padLeft(2, '0');
    return '${local.year}-${twoDigits(local.month)}-${twoDigits(local.day)}';
  }

  Widget _buildInvitationCourseSelection({
    required ThemeData theme,
    required AsyncValue<List<CourseStudio>> coursesAsync,
    required bool enabled,
  }) {
    return coursesAsync.when(
      loading: () => Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 12,
        runSpacing: 8,
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          Text('Kurser laddas...', style: theme.textTheme.bodyMedium),
        ],
      ),
      error: (_, _) => Text(
        'Kurserna kunde inte laddas.',
        style: theme.textTheme.bodyMedium?.copyWith(
          color: theme.colorScheme.error,
        ),
      ),
      data: (courses) {
        final grantCourses = _invitationCourseGrantCandidates(courses);
        if (grantCourses.isEmpty) {
          return Text(
            'Du har inga kurser att lägga till i inbjudan ännu.',
            style: theme.textTheme.bodyMedium,
          );
        }

        return Opacity(
          opacity: enabled ? 1 : 0.55,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Kurser',
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              for (final course in grantCourses)
                CheckboxListTile(
                  value: _selectedInvitationCourseIds.contains(
                    course.id.trim(),
                  ),
                  onChanged: enabled && !_sendingInvitation
                      ? (selected) => _setInvitationCourseSelected(
                          course.id,
                          selected ?? false,
                        )
                      : null,
                  title: Text(course.title),
                  subtitle: Text(_coursePositionLabel(course)),
                  controlAffinity: ListTileControlAffinity.leading,
                  contentPadding: EdgeInsets.zero,
                  dense: true,
                ),
            ],
          ),
        );
      },
    );
  }

  Widget _buildSpecialOfferSection(
    BuildContext context, {
    required ThemeData theme,
    required AsyncValue<List<CourseStudio>> coursesAsync,
  }) {
    final specialOfferAsync = ref.watch(teacherSpecialOfferExecutionProvider);
    final courses = coursesAsync.valueOrNull ?? const <CourseStudio>[];
    final currentSpecialOffer = specialOfferAsync.valueOrNull;
    final currentOfferEditable =
        currentSpecialOffer == null ||
        currentSpecialOffer.lifecycleStatus != 'archived';
    final canOpenOfferEditor =
        _specialOfferAction == null &&
        coursesAsync.hasValue &&
        courses.isNotEmpty &&
        currentOfferEditable;
    final canCreateOffer = currentSpecialOffer == null && canOpenOfferEditor;
    final hasActiveOfferLinks =
        ref
            .watch(teacherActiveOfferLinksProvider)
            .valueOrNull
            ?.items
            .isNotEmpty ??
        false;

    return GlassCard(
      padding: const EdgeInsets.all(24),
      opacity: 0.16,
      borderColor: Colors.white.withValues(alpha: 0.15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          LayoutBuilder(
            builder: (context, constraints) {
              final heading = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Erbjudanden',
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 12),
                  Text(
                    'Hantera erbjudandets bild, pris och aktuella läge.',
                    style: theme.textTheme.bodyMedium,
                  ),
                ],
              );
              final action = currentSpecialOffer == null
                  ? GradientButton.icon(
                      onPressed: canCreateOffer
                          ? () => _editSpecialOffer(
                              context,
                              courses: courses,
                              currentOffer: null,
                            )
                          : null,
                      icon: _specialOfferAction == 'save'
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.local_offer_outlined),
                      label: const Text('Skapa erbjudande'),
                    )
                  : null;

              if (constraints.maxWidth < 360) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    heading,
                    if (action != null) ...[const SizedBox(height: 12), action],
                  ],
                );
              }

              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: heading),
                  if (action != null) ...[const SizedBox(width: 12), action],
                ],
              );
            },
          ),
          const SizedBox(height: 20),
          const TeacherActiveOfferLinksPanel(),
          specialOfferAsync.when(
            loading: () => const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: LinearProgressIndicator(minHeight: 2),
            ),
            error: (error, stackTrace) => Text(
              'Erbjudandet kunde inte laddas.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
            data: (offer) {
              if (offer == null) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Du saknar ett eget erbjudande för en kampanj just nu.',
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      coursesAsync.hasValue && courses.isEmpty
                          ? 'Skapa först en kurs i Studio. Därefter kan du skapa och aktivera ett eget erbjudande för en mejlkampanj.'
                          : 'Välj Skapa erbjudande, lägg till kurser och pris och aktivera erbjudandet. '
                                'Då kan du skapa en mejlkampanj för ditt eget erbjudande.',
                      style: theme.textTheme.bodyMedium,
                    ),
                    if (hasActiveOfferLinks)
                      Text(
                        'Plattformens introerbjudanden går att dela via verifierade länkar.',
                        style: theme.textTheme.bodyMedium,
                      ),
                  ],
                );
              }

              final generatingImage = _specialOfferAction == 'generate';
              final regeneratingImage = _specialOfferAction == 'regenerate';

              final preparingOffer = _specialOfferAction == 'prepare';
              final activatingOffer = _specialOfferAction == 'activate';
              final archivingOffer = _specialOfferAction == 'archive';
              final creatingShareLink = _specialOfferAction == 'share_link';
              final statusLabel = _specialOfferStatusLabel(
                offer,
                preparing: preparingOffer,
                activating: activatingOffer,
              );
              final statusIcon = _specialOfferStatusIcon(
                offer,
                preparing: preparingOffer,
                activating: activatingOffer,
              );

              final surface = _specialOfferExpanded
                  ? _buildSpecialOfferExpandedSurface(
                      context,
                      theme: theme,
                      courses: courses,
                      offer: offer,
                      canOpenOfferEditor: canOpenOfferEditor,
                      statusIcon: statusIcon,
                      statusLabel: statusLabel,
                      generatingImage: generatingImage,
                      regeneratingImage: regeneratingImage,
                      preparingOffer: preparingOffer,
                      activatingOffer: activatingOffer,
                      archivingOffer: archivingOffer,
                      creatingShareLink: creatingShareLink,
                    )
                  : _buildSpecialOfferCompactSurface(
                      context,
                      theme: theme,
                      offer: offer,
                      statusIcon: statusIcon,
                      statusLabel: statusLabel,
                    );

              return AnimatedSize(
                duration: const Duration(milliseconds: 180),
                curve: Curves.easeOut,
                alignment: Alignment.topCenter,
                child: surface,
              );
            },
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final coursesAsync = ref.watch(studioCoursesProvider);
    final courseFamiliesAsync = ref.watch(studioCourseFamiliesProvider);
    ref.watch(offerCampaignsProvider);
    return AppScaffold(
      title: 'Kurstudio',
      maxContentWidth: 980,
      logoSize: 0,
      showHomeAction: false,
      onBack: () => context.goNamed(AppRoute.home),
      actions: const [TopNavActionButtons()],
      contentPadding: EdgeInsets.zero,
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 32, 16, 48),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Studio för lärare',
                style: theme.textTheme.headlineMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Hantera dina kurser, publicera nytt innehåll och följ din katalog.',
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 24),
              Align(
                alignment: Alignment.centerLeft,
                child: GradientButton.icon(
                  onPressed: () =>
                      context.pushNamed(AppRoute.studioDiplomering),
                  icon: const Icon(Icons.school_outlined),
                  label: const Text('Diplomering'),
                ),
              ),
              const SizedBox(height: 24),
              const TeacherClassroomEntrySection(),
              const SizedBox(height: 24),
              _buildSpecialOfferSection(
                context,
                theme: theme,
                coursesAsync: coursesAsync,
              ),
              const SizedBox(height: 24),
              GlassCard(
                padding: const EdgeInsets.all(24),
                opacity: 0.16,
                borderColor: Colors.white.withValues(alpha: 0.15),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Lärarprofil',
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'Publicera din personliga lärarsida med kort bio och ordnade innehållsblock.',
                      style: theme.textTheme.bodyMedium,
                    ),
                    const SizedBox(height: 16),
                    GradientButton.icon(
                      onPressed: () =>
                          context.goNamed(AppRoute.teacherIdentityStudio),
                      icon: const Icon(Icons.verified_user_outlined),
                      label: const Text('Redigera lärarprofil'),
                    ),
                  ],
                ),
              ),
              GlassCard(
                padding: const EdgeInsets.all(24),
                opacity: 0.16,
                borderColor: Colors.white.withValues(alpha: 0.15),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Media-spelaren',
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      'Välj vilka meditationer och livesändningar som ska presenteras på din offentliga sida. Ladda upp omslag, redigera titlar och styr ordningen.',
                      style: theme.textTheme.bodyMedium,
                    ),
                    const SizedBox(height: 16),
                    GradientButton.icon(
                      onPressed: () => context.goNamed(AppRoute.studioProfile),
                      icon: const Icon(Icons.person_outline),
                      label: const Text('Öppna spelarens kontrollpanel'),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 24),
              _buildDirectAccessGrantCard(
                context: context,
                theme: theme,
                coursesAsync: coursesAsync,
                familiesAsync: courseFamiliesAsync,
              ),
              const SizedBox(height: 24),
              GlassCard(
                padding: const EdgeInsets.all(24),
                opacity: 0.16,
                borderColor: Colors.white.withValues(alpha: 0.15),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'Mina kurser',
                            style: theme.textTheme.titleLarge?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                        GradientButton.icon(
                          onPressed: () =>
                              context.goNamed(AppRoute.teacherEditor),
                          icon: const Icon(Icons.add_circle_outline),
                          label: const Text('Skapa kurs'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 20),
                    coursesAsync.when(
                      loading: () => const Padding(
                        padding: EdgeInsets.symmetric(vertical: 32),
                        child: Center(child: CircularProgressIndicator()),
                      ),
                      error: (error, stackTrace) => Padding(
                        padding: const EdgeInsets.symmetric(vertical: 24),
                        child: Text(
                          'Kurserna kunde inte laddas.',
                          style: theme.textTheme.bodyMedium?.copyWith(
                            color: theme.colorScheme.error,
                          ),
                        ),
                      ),
                      data: (courses) {
                        final visibleCourses = courses
                            .where((course) {
                              final id = course.id.trim();
                              if (id.isEmpty) return true;
                              return !_hiddenCourseIds.contains(id);
                            })
                            .toList(growable: false);
                        if (visibleCourses.isEmpty) {
                          return Column(
                            children: [
                              Icon(
                                Icons.auto_awesome,
                                size: 52,
                                color: theme.colorScheme.primary.withValues(
                                  alpha: 0.75,
                                ),
                              ),
                              const SizedBox(height: 12),
                              Text(
                                'Du har inga kurser ännu.',
                                style: theme.textTheme.titleMedium?.copyWith(
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                              const SizedBox(height: 8),
                              Text(
                                'Skapa din första kurs för att komma igång.',
                                textAlign: TextAlign.center,
                                style: theme.textTheme.bodyMedium,
                              ),
                              const SizedBox(height: 16),
                              GradientButton(
                                onPressed: () =>
                                    context.goNamed(AppRoute.teacherEditor),
                                child: const Text('Skapa första kursen'),
                              ),
                            ],
                          );
                        }
                        return Column(
                          children: [
                            for (final course in visibleCourses)
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical: 8,
                                ),
                                child: GlassCard(
                                  opacity: 0.18,
                                  borderColor: Colors.white.withValues(
                                    alpha: 0.18,
                                  ),
                                  padding: const EdgeInsets.all(18),
                                  onTap: () {
                                    final id = course.id;
                                    context.goNamed(
                                      AppRoute.teacherEditor,
                                      extra: CourseEditorRouteArgs(
                                        courseId: id,
                                      ),
                                    );
                                  },
                                  child: Row(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              course.title,
                                              style: theme.textTheme.titleMedium
                                                  ?.copyWith(
                                                    fontWeight: FontWeight.w600,
                                                  ),
                                            ),
                                            const SizedBox(height: 6),
                                            Wrap(
                                              spacing: 12,
                                              runSpacing: 6,
                                              children: [
                                                _CourseBadge(
                                                  icon: Icons.route_outlined,
                                                  label: _coursePositionLabel(
                                                    course,
                                                  ),
                                                ),
                                                _CourseBadge(
                                                  icon: Icons.schedule_outlined,
                                                  label: _courseReleaseLabel(
                                                    course,
                                                  ),
                                                ),
                                              ],
                                            ),
                                          ],
                                        ),
                                      ),
                                      const SizedBox(width: 12),
                                      Row(
                                        mainAxisSize: MainAxisSize.min,
                                        children: [
                                          Builder(
                                            builder: (context) {
                                              final courseId = course.id;
                                              final isDeleting =
                                                  _deletingCourseIds.contains(
                                                    courseId,
                                                  );
                                              return IconButton(
                                                tooltip: 'Ta bort kurs',
                                                onPressed: isDeleting
                                                    ? null
                                                    : () =>
                                                          _confirmAndDeleteCourse(
                                                            context,
                                                            course,
                                                          ),
                                                icon: isDeleting
                                                    ? const SizedBox(
                                                        width: 20,
                                                        height: 20,
                                                        child:
                                                            CircularProgressIndicator(
                                                              strokeWidth: 2,
                                                            ),
                                                      )
                                                    : Icon(
                                                        Icons.delete_outline,
                                                        color: theme
                                                            .colorScheme
                                                            .onSurfaceVariant,
                                                      ),
                                              );
                                            },
                                          ),
                                          Icon(
                                            Icons.chevron_right,
                                            color: theme
                                                .colorScheme
                                                .onSurfaceVariant,
                                          ),
                                        ],
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                          ],
                        );
                      },
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 24),
              StudioCollapsibleCard(
                key: const ValueKey<String>('invitation_grant_card'),
                collapsedByDefault: true,
                toggleButtonKey: const ValueKey<String>(
                  'invitation_grant_toggle',
                ),
                title: 'Skapa inbjudningskod',
                subtitle:
                    'Personlig medlemsinbjudan med tillfällig tillgång utan att starta en provperiod.',
                statusText: 'Medlemskap ${_grantMembership ? 'på' : 'av'}',
                borderColor: Colors.white.withValues(alpha: 0.15),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    TextFormField(
                      controller: _invitationEmailCtrl,
                      keyboardType: TextInputType.emailAddress,
                      decoration: const InputDecoration(
                        labelText: 'E-post',
                        hintText: 'demo-03ab67d@example.invalid',
                      ),
                    ),
                    const SizedBox(height: 12),
                    SwitchListTile(
                      key: const ValueKey<String>(
                        'invitation_membership_toggle',
                      ),
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Ge medlemskap'),
                      value: _grantMembership,
                      onChanged: _sendingInvitation
                          ? null
                          : (value) {
                              setState(() => _grantMembership = value);
                            },
                    ),
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Ge kurser'),
                      value: _grantCourses,
                      onChanged: _sendingInvitation
                          ? null
                          : (value) {
                              setState(() => _grantCourses = value);
                            },
                    ),
                    const SizedBox(height: 12),
                    LayoutBuilder(
                      builder: (context, constraints) {
                        final durationField = TextFormField(
                          controller: _invitationDurationCtrl,
                          enabled: _grantMembership && !_sendingInvitation,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Längd'),
                        );
                        final unitField = DropdownButtonFormField<String>(
                          isExpanded: true,
                          initialValue: _invitationDurationUnit,
                          decoration: const InputDecoration(labelText: 'Enhet'),
                          items: const [
                            DropdownMenuItem(
                              value: 'days',
                              child: Text('Dagar'),
                            ),
                            DropdownMenuItem(
                              value: 'months',
                              child: Text('Månader'),
                            ),
                          ],
                          onChanged: !_grantMembership || _sendingInvitation
                              ? null
                              : (value) {
                                  if (value == null) return;
                                  setState(
                                    () => _invitationDurationUnit = value,
                                  );
                                },
                        );

                        if (constraints.maxWidth < 360) {
                          return Column(
                            children: [
                              durationField,
                              const SizedBox(height: 12),
                              unitField,
                            ],
                          );
                        }

                        return Row(
                          children: [
                            Expanded(child: durationField),
                            const SizedBox(width: 12),
                            Expanded(child: unitField),
                          ],
                        );
                      },
                    ),
                    const SizedBox(height: 16),
                    _buildInvitationCourseSelection(
                      theme: theme,
                      coursesAsync: coursesAsync,
                      enabled: _grantCourses && !_sendingInvitation,
                    ),
                    const SizedBox(height: 16),
                    GradientButton(
                      onPressed: _sendingInvitation
                          ? null
                          : () => _sendInvitation(
                              context,
                              courses:
                                  coursesAsync.valueOrNull ??
                                  const <CourseStudio>[],
                            ),
                      child: _sendingInvitation
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('Skicka inbjudan'),
                    ),
                    if (_invitationSuccessMessage != null) ...[
                      const SizedBox(height: 16),
                      Row(
                        children: [
                          Icon(
                            Icons.check_circle_outline,
                            color: theme.colorScheme.primary,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _invitationSuccessMessage!,
                              style: theme.textTheme.bodyMedium?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _DirectAccessConfirmationRow extends StatelessWidget {
  const _DirectAccessConfirmationRow({
    required this.label,
    required this.value,
  });

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: theme.textTheme.labelMedium?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 2),
          Text(value, style: theme.textTheme.bodyMedium),
        ],
      ),
    );
  }
}

class _CourseBadge extends StatelessWidget {
  const _CourseBadge({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16, color: theme.colorScheme.onSurface),
            const SizedBox(width: 6),
            Flexible(
              child: Text(
                label,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w500,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _SpecialOfferDraft {
  const _SpecialOfferDraft({
    this.educationDurationMonths,
    required this.productTitle,
    required this.productDescription,
    required this.productTagline,
    required this.priceAmountCents,
    required this.courseIds,
  });

  final String productTitle;
  final int? educationDurationMonths;
  final String productDescription;
  final String productTagline;
  final int priceAmountCents;
  final List<String> courseIds;
}
