import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;

const proOperatorBundleId = 'pro.operator.v1';
const proStatusCodes = {
  'not_chosen',
  'chosen',
  'applied',
  'approved',
  'active',
  'rejected',
  'suspended',
};
const proDecisionBlocks = {
  'none',
  'conflict',
  'relation_unknown',
  'teacher_role',
  'account_inactive',
};

Map<String, Object?> proMap(Object? value) {
  if (value is! Map) throw StateError('Missing pro object');
  return Map<String, Object?>.from(value);
}

String proString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing pro string');
  }
  return value;
}

String? proOptionalString(Object? value) {
  if (value == null) return null;
  return proString(value);
}

List<Object?> proList(Object? value) {
  if (value is! List) throw StateError('Missing pro list');
  return value.cast<Object?>();
}

class ProText {
  ProText.fromResponse(Object? raw) {
    final row = proMap(raw);
    body = proString(row['body']);
    title = proOptionalString(row['title']);
    for (final value in [body, title]) {
      if (value != null && RegExp(r'\{[^{}]+\}').hasMatch(value)) {
        throw StateError('Unresolved pro text');
      }
    }
  }
  late final String body;
  late final String? title;
}

const _forbidden = {
  'email',
  'phone',
  'reflection',
  'report',
  'note',
  'notes',
  'answers',
  'answer_keys',
  'attempts',
  'payment',
  'payments',
  'credential_number',
  'badges',
  'teacher',
  'membership',
  'tier',
  'choice_events',
  'status_history',
};

void rejectPrivate(Object? value) {
  if (value is Map) {
    if (value.keys.any((k) => _forbidden.contains(k))) {
      throw StateError('Private field in reviewer projection');
    }
    for (final child in value.values) {
      rejectPrivate(child);
    }
  } else if (value is List) {
    for (final child in value) {
      rejectPrivate(child);
    }
  }
}

SurfaceTextBundle proOperatorTexts(Map<String, Object?> envelope) =>
    SurfaceTextBundle.parseRequired(
      envelope['text_bundles'],
      bundleIds: const {proOperatorBundleId},
    );

class ProRefusal implements Exception {
  const ProRefusal({required this.code, required this.message, this.status});
  final String code;
  final String message;
  final int? status;
  static ProRefusal? fromResponse(Object? data, int? status) {
    if (data is! Map || data['detail'] is! Map) return null;
    final detail = data['detail'] as Map;
    final code = detail['code'];
    final message = detail['message'];
    final facts = detail['facts'];
    if (code is! String ||
        message is! String ||
        message.trim().isEmpty ||
        facts is! Map ||
        RegExp(r'\{[^{}]+\}').hasMatch(message)) {
      return null;
    }
    return ProRefusal(code: code, message: message, status: status);
  }
}

class ProSurfaceDark implements Exception {
  const ProSurfaceDark();
}

class ProUnknownOutcome implements Exception {
  const ProUnknownOutcome(this.commandId);
  final String commandId;
}

class ProQueueItem {
  ProQueueItem.fromResponse(Object? raw) {
    final row = proMap(raw);
    applicationRef = proString(row['application_ref']);
    subjectRef = proString(row['subject_ref']);
    submittedDisplay = proString(row['submitted_display']);
    subjectDisplay = proOptionalString(row['subject_display']);
    decisionBlock = proString(row['decision_block']);
    if (!proDecisionBlocks.contains(decisionBlock)) {
      throw StateError('Unknown decision block');
    }
    blockPresentation = row['decision_block_presentation'] == null
        ? null
        : ProText.fromResponse(row['decision_block_presentation']);
    if ((decisionBlock == 'none') != (blockPresentation == null)) {
      throw StateError('Block presentation mismatch');
    }
  }
  late final String applicationRef, subjectRef, submittedDisplay;
  late final String? subjectDisplay;
  late final String decisionBlock;
  late final ProText? blockPresentation;
}

class ProQueue {
  ProQueue.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    rejectPrivate(envelope['data']);
    final row = proMap(envelope['data']);
    presentation = ProText.fromResponse(row['presentation']);
    items = proList(
      row['items'],
    ).map(ProQueueItem.fromResponse).toList(growable: false);
    nextCursor = proOptionalString(row['next_cursor']);
    moreLabel = row['list_presentation'] == null
        ? null
        : proString(proMap(row['list_presentation'])['more_label']);
    if ((nextCursor == null) != (moreLabel == null)) {
      throw StateError('Cursor without label');
    }
    text = proOperatorTexts(envelope);
    entryLabel = row['entry_presentation'] == null
        ? null
        : proString(proMap(row['entry_presentation'])['label']);
  }
  late final ProText presentation;

  late final String? entryLabel;
  late final List<ProQueueItem> items;
  late final String? nextCursor, moreLabel;
  late final SurfaceTextBundle text;
}

class ProReasonOption {
  ProReasonOption.fromResponse(Object? raw) {
    final row = proMap(raw);
    code = proString(row['reason_code']);
    label = proString(proMap(row['presentation'])['label']);
  }
  late final String code, label;
}

class ProOperatorAction {
  ProOperatorAction.fromResponse(Object? raw) {
    final row = proMap(raw);
    kind = proString(row['kind']);
    if (!const {
      'approve',
      'reject',
      'suspend',
      'reinstate',
      'keep_suspended',
    }.contains(kind)) {
      throw StateError('Unknown operator action');
    }
    label = proString(proMap(row['presentation'])['label']);
    final needsReasons = kind == 'reject' || kind == 'suspend';
    reasonOptions = needsReasons
        ? proList(
            row['reason_options'],
          ).map(ProReasonOption.fromResponse).toList(growable: false)
        : const [];
    reasonSelectorLabel = needsReasons
        ? proString(row['reason_selector_label'])
        : null;
    if (needsReasons && reasonOptions.isEmpty) {
      throw StateError('Reason action without options');
    }
  }
  late final String kind, label;
  late final List<ProReasonOption> reasonOptions;
  late final String? reasonSelectorLabel;
}

class ProK1Profile {
  ProK1Profile.fromResponse(Object? raw) {
    final row = proMap(raw);
    if (row.keys.toSet().difference({
      'display_name',
      'photo_url',
      'bio',
    }).isNotEmpty) {
      throw StateError('K1 profile carries extra fields');
    }
    displayName = proOptionalString(row['display_name']);
    photoUrl = proOptionalString(row['photo_url']);
    bio = proOptionalString(row['bio']);
  }
  late final String? displayName, photoUrl, bio;
}

class ProDecisionRow {
  ProDecisionRow.fromResponse(Object? raw) {
    final row = proMap(raw);
    decisionRef = proString(row['decision_ref']);
    kind = proString(row['kind']);
    decidedDisplay = proString(row['decided_display']);
    presentation = ProText.fromResponse(row['presentation']);
  }
  late final String decisionRef, kind, decidedDisplay;
  late final ProText presentation;
}

class ProApplicationRow {
  ProApplicationRow.fromResponse(Object? raw) {
    final row = proMap(raw);
    applicationRef = proString(row['application_ref']);
    state = proString(row['state']);
    stateLabel = proString(row['state_label']);
  }
  late final String applicationRef, state, stateLabel;
}

class ProFamilyRightRow {
  ProFamilyRightRow.fromResponse(Object? raw) {
    final row = proMap(raw);
    familyTitle = proString(row['family_title']);
    state = proString(row['state']);
    presentation = ProText.fromResponse(row['presentation']);
  }
  late final String familyTitle, state;
  late final ProText presentation;
}

class ProValidDiploma {
  ProValidDiploma.fromResponse(Object? raw) {
    final row = proMap(raw);
    familyTitle = proString(row['family_title']);
    if (row['exists'] != true) {
      throw StateError('Diploma fact must be positive');
    }
  }
  late final String familyTitle;
}

class ProReviewBasis {
  ProReviewBasis.fromResponse(Object? raw) {
    final row = proMap(raw);
    if (row.keys.toSet().difference({
      'status',
      'suspension_persists',
      'applications',
      'decisions',
      'family_rights',
      'valid_diplomas',
    }).isNotEmpty) {
      throw StateError('Review basis carries extra fields');
    }
    applications = proList(
      row['applications'],
    ).map(ProApplicationRow.fromResponse).toList(growable: false);
    decisions = proList(
      row['decisions'],
    ).map(ProDecisionRow.fromResponse).toList(growable: false);
    familyRights = proList(
      row['family_rights'],
    ).map(ProFamilyRightRow.fromResponse).toList(growable: false);
    validDiplomas = proList(
      row['valid_diplomas'],
    ).map(ProValidDiploma.fromResponse).toList(growable: false);
  }
  late final List<ProApplicationRow> applications;
  late final List<ProDecisionRow> decisions;
  late final List<ProFamilyRightRow> familyRights;
  late final List<ProValidDiploma> validDiplomas;
}

class ProReview {
  ProReview.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    rejectPrivate(envelope['data']);
    final row = proMap(envelope['data']);
    applicationRef = proString(row['application_ref']);
    subjectRef = proString(row['subject_ref']);
    if (row['state'] != 'submitted' || row['status'] != 'applied') {
      throw StateError('Review read is only the pending application');
    }
    presentation = ProText.fromResponse(row['presentation']);
    submittedDisplay = proString(row['submitted_display']);
    revision = proString(row['revision']);
    basis = ProReviewBasis.fromResponse(row['review_basis']);
    profile = ProK1Profile.fromResponse(row['k1_profile']);
    decisionBlock = proString(row['decision_block']);
    blockPresentation = row['decision_block_presentation'] == null
        ? null
        : ProText.fromResponse(row['decision_block_presentation']);
    actions = proList(
      row['actions'],
    ).map(ProOperatorAction.fromResponse).toList(growable: false);
    if (actions.any((a) => a.kind != 'approve' && a.kind != 'reject')) {
      throw StateError('Review read offers only approve or reject');
    }
    text = proOperatorTexts(envelope);
  }
  late final String applicationRef,
      subjectRef,
      submittedDisplay,
      revision,
      decisionBlock;
  late final ProText presentation;
  late final ProText? blockPresentation;
  late final ProReviewBasis basis;
  late final ProK1Profile profile;
  late final List<ProOperatorAction> actions;
  late final SurfaceTextBundle text;
}

class ProAccount {
  ProAccount.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    rejectPrivate(envelope['data']);
    final row = proMap(envelope['data']);
    subjectRef = proString(row['subject_ref']);
    status = proString(row['status']);
    if (!proStatusCodes.contains(status)) throw StateError('Unknown status');
    revision = proString(row['revision']);
    profile = ProK1Profile.fromResponse(row['k1_profile']);
    validDiplomas = proList(
      row['valid_diplomas'],
    ).map(ProValidDiploma.fromResponse).toList(growable: false);
    suspensionPersists = row['suspension_persists'] == true;
    suspensionLabel = proOptionalString(row['suspension_label']);
    if (suspensionPersists != (suspensionLabel != null)) {
      throw StateError('Suspension label mismatch');
    }
    presentation = ProText.fromResponse(row['presentation']);
    subjectDisplay = proOptionalString(row['subject_display']);
    applications = proList(
      row['applications'],
    ).map(ProApplicationRow.fromResponse).toList(growable: false);
    decisions = proList(
      row['decisions'],
    ).map(ProDecisionRow.fromResponse).toList(growable: false);
    familyRights = proList(
      row['family_rights'],
    ).map(ProFamilyRightRow.fromResponse).toList(growable: false);
    decisionBlock = proString(row['decision_block']);
    blockPresentation = row['decision_block_presentation'] == null
        ? null
        : ProText.fromResponse(row['decision_block_presentation']);
    actions = proList(
      row['actions'],
    ).map(ProOperatorAction.fromResponse).toList(growable: false);
    if (actions.any((a) => a.kind == 'approve' || a.kind == 'reject')) {
      throw StateError('Account read never offers review decisions');
    }
    text = proOperatorTexts(envelope);
  }
  late final String subjectRef, status, revision, decisionBlock;
  late final String? subjectDisplay, suspensionLabel;
  late final bool suspensionPersists;
  late final ProK1Profile profile;
  late final List<ProValidDiploma> validDiplomas;
  late final ProText presentation;
  late final ProText? blockPresentation;
  late final List<ProApplicationRow> applications;
  late final List<ProDecisionRow> decisions;
  late final List<ProFamilyRightRow> familyRights;
  late final List<ProOperatorAction> actions;
  late final SurfaceTextBundle text;
}

class ProAccountListItem {
  ProAccountListItem.fromResponse(Object? raw) {
    final row = proMap(raw);
    subjectRef = proString(row['subject_ref']);
    status = proString(row['status']);
    statusLabel = proString(row['status_label']);
    suspensionPersists = row['suspension_persists'] == true;
    suspensionLabel = proOptionalString(row['suspension_label']);
    subjectDisplay = proOptionalString(row['subject_display']);
  }
  late final String subjectRef, status, statusLabel;
  late final String? suspensionLabel, subjectDisplay;
  late final bool suspensionPersists;
}

class ProAccountList {
  ProAccountList.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    rejectPrivate(envelope['data']);
    final row = proMap(envelope['data']);
    presentation = ProText.fromResponse(row['presentation']);
    items = proList(
      row['items'],
    ).map(ProAccountListItem.fromResponse).toList(growable: false);
    nextCursor = proOptionalString(row['next_cursor']);
    moreLabel = row['list_presentation'] == null
        ? null
        : proString(proMap(row['list_presentation'])['more_label']);
    text = proOperatorTexts(envelope);
  }
  late final ProText presentation;
  late final List<ProAccountListItem> items;
  late final String? nextCursor, moreLabel;
  late final SurfaceTextBundle text;
}

class ProDecisionReceipt {
  ProDecisionReceipt.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    rejectPrivate(envelope['data']);
    final row = proMap(envelope['data']);
    decisionRef = proString(row['decision_ref']);
    subjectRef = proString(row['subject_ref']);
    statusAfterLabel = proString(row['status_after_label']);
    decidedDisplay = proString(row['decided_display']);
    presentation = ProText.fromResponse(row['presentation']);
  }
  late final String decisionRef, subjectRef, statusAfterLabel, decidedDisplay;
  late final ProText presentation;
}

class ProCommandRead {
  ProCommandRead.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    final row = proMap(envelope['data']);
    commandId = proString(row['command_id']);
    if (row['state'] != 'recorded') throw StateError('Command read state');
    final result = proMap(row['result']);
    if (result['kind'] != 'decision_receipt') {
      throw StateError('Reviewer command read is a decision receipt');
    }
    receipt = ProDecisionReceipt.fromResponse({
      'data': result['receipt'],
      'text_bundles': envelope['text_bundles'],
    });
    presentation = ProText.fromResponse(row['presentation']);
  }
  late final String commandId;
  late final ProDecisionReceipt receipt;
  late final ProText presentation;
}
