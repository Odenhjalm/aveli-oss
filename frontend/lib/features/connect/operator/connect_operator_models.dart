import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;

export 'package:aveli/features/connect/member/connect_account_models.dart'
    show ConnectRefusal, ConnectSurfaceDark, ConnectUnknownOutcome;

const connectOperatorBundleId = 'connect.operator.v1';
const connectOperatorStatuses = {
  'creating',
  'creation_escalated',
  'onboarding_required',
  'action_required',
  'restricted',
  'verification_pending',
  'ready',
  'unknown',
  'closed',
};
const connectReadinessClasses = {
  'onboarding_required',
  'action_required',
  'restricted',
  'verification_pending',
  'ready',
  'unknown',
};
const connectCreationStates = {
  'none',
  'pending',
  'awaiting_probe_closure',
  'escalated',
  'completed',
};
const connectClosureReasons = {
  'review_close',
  'account_deleted',
  'learner_request',
  'probe',
};
const connectDecisionKinds = {
  'creation_resumed',
  'review_retain',
  'review_close',
  'closure',
  'closure_retain',
};
const connectDecisionBlocks = {'none', 'account_inactive'};
const connectOperatorQueues = {'escalated', 'review_due', 'closure_pending'};

Map<String, Object?> opMap(Object? value) {
  if (value is! Map) throw StateError('Missing operator object');
  return Map<String, Object?>.from(value);
}

String opString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing operator string');
  }
  return value;
}

String? opOptionalString(Object? value) {
  if (value == null) return null;
  return opString(value);
}

List<Object?> opList(Object? value) {
  if (value is! List) throw StateError('Missing operator list');
  return value.cast<Object?>();
}

final _template = RegExp(r'\{[^{}]+\}');

class ConnectOperatorText {
  ConnectOperatorText.fromResponse(Object? raw) {
    final row = opMap(raw);
    body = opString(row['body']);
    title = opOptionalString(row['title']);
    for (final value in [body, title]) {
      if (value != null && _template.hasMatch(value)) {
        throw StateError('Unresolved operator text');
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
  'payment',
  'payments',
  'credential_number',
  'pro_status',
  'application',
  'applications',
  'suspension',
  'suspension_persists',
  'latest_answer',
  'choice',
  'teacher',
  'tax_id',
  'tax_number',
  'url',
  'event_content',
  'signature',
};

void rejectPrivateOperator(Object? value) {
  if (value is Map) {
    if (value.keys.any((k) => _forbidden.contains(k))) {
      throw StateError('Private field in operator projection');
    }
    for (final child in value.values) {
      rejectPrivateOperator(child);
    }
  } else if (value is List) {
    for (final child in value) {
      rejectPrivateOperator(child);
    }
  }
}

SurfaceTextBundle connectOperatorTexts(Map<String, Object?> envelope) =>
    SurfaceTextBundle.parseRequired(
      envelope['text_bundles'],
      bundleIds: const {connectOperatorBundleId},
    );

class ConnectOperatorListItem {
  ConnectOperatorListItem.fromResponse(Object? raw) {
    final row = opMap(raw);
    subjectRef = opString(row['subject_ref']);
    subjectDisplay = (row['subject_display'] as String?) ?? '';
    status = opString(row['status']);
    if (!connectOperatorStatuses.contains(status)) {
      throw StateError('Unknown operator status');
    }
    statusLabel = opString(row['status_label']);
    final dormantRaw = row['dormant'];
    if (dormantRaw != null && dormantRaw is! bool) {
      throw StateError('dormant must be bool or null');
    }
    dormant = dormantRaw as bool?;
    dormancyLabel = opOptionalString(row['dormancy_label']);
    if ((dormant == null) != (dormancyLabel == null)) {
      throw StateError('Dormancy label mismatch');
    }
  }
  late final String subjectRef, subjectDisplay, status, statusLabel;
  late final bool? dormant;
  late final String? dormancyLabel;
}

class ConnectOperatorList {
  ConnectOperatorList.fromResponse(Object? raw) {
    final envelope = opMap(raw);
    rejectPrivateOperator(envelope['data']);
    final row = opMap(envelope['data']);
    presentation = ConnectOperatorText.fromResponse(row['presentation']);
    selectionLabel = opString(row['selection_label']);
    items = opList(
      row['items'],
    ).map(ConnectOperatorListItem.fromResponse).toList(growable: false);
    nextCursor = opOptionalString(row['next_cursor']);
    moreLabel = row['list_presentation'] == null
        ? null
        : opString(opMap(row['list_presentation'])['more_label']);
    if ((nextCursor == null) != (moreLabel == null)) {
      throw StateError('Cursor without label');
    }
    text = connectOperatorTexts(envelope);
  }
  late final ConnectOperatorText presentation;
  late final String selectionLabel;
  late final List<ConnectOperatorListItem> items;
  late final String? nextCursor, moreLabel;
  late final SurfaceTextBundle text;
}

class ConnectReadinessRow {
  ConnectReadinessRow.fromResponse(Object? raw) {
    final row = opMap(raw);
    readinessClass = opString(row['class']);
    if (!connectReadinessClasses.contains(readinessClass)) {
      throw StateError('Unknown readiness class');
    }
    label = opString(row['label']);
    value = opString(row['value']);
    observedLabel = opString(row['observed_label']);
    observedDisplay = opString(row['observed_display']);
  }
  late final String readinessClass, label, value, observedLabel, observedDisplay;
}

class ConnectDecisionRow {
  ConnectDecisionRow.fromResponse(Object? raw) {
    final row = opMap(raw);
    decisionRef = opString(row['decision_ref']);
    kind = opString(row['kind']);
    if (!connectDecisionKinds.contains(kind)) {
      throw StateError('Unknown decision kind');
    }
    decidedDisplay = opString(row['decided_display']);
    presentation = ConnectOperatorText.fromResponse(row['presentation']);
  }
  late final String decisionRef, kind, decidedDisplay;
  late final ConnectOperatorText presentation;
}

class ConnectOperatorAction {
  ConnectOperatorAction.fromResponse(Object? raw) {
    final row = opMap(raw);
    kind = opString(row['kind']);
    if (!const {'resume_creation', 'review', 'close'}.contains(kind)) {
      throw StateError('Unknown operator action');
    }
    label = opString(opMap(row['presentation'])['label']);
    if (kind == 'resume_creation') {
      if (row.containsKey('outcomes')) throw StateError('Resume has no outcomes');
      outcomes = const [];
      return;
    }
    outcomes = opList(row['outcomes']).map(opString).toList(growable: false);
    if (outcomes.isEmpty ||
        outcomes.any((o) => !const {'retain', 'close'}.contains(o))) {
      throw StateError('Action without a valid outcome');
    }
  }
  late final String kind, label;
  late final List<String> outcomes;
}

class ConnectOperatorAccount {
  ConnectOperatorAccount.fromResponse(Object? raw) {
    final envelope = opMap(raw);
    rejectPrivateOperator(envelope['data']);
    final row = opMap(envelope['data']);
    subjectRef = opString(row['subject_ref']);
    revision = opString(row['revision']);
    subjectDisplay = (row['subject_display'] as String?) ?? '';
    presentation = ConnectOperatorText.fromResponse(row['presentation']);
    status = opString(row['status']);
    if (!connectOperatorStatuses.contains(status)) {
      throw StateError('Unknown operator status');
    }
    statusLabel = opString(row['status_label']);
    final account = row['provider_account'];
    providerAccountLabel = account == null ? null : opString(opMap(account)['label']);
    providerAccountValue = account == null ? null : opString(opMap(account)['value']);
    readiness = row['readiness'] == null
        ? null
        : ConnectReadinessRow.fromResponse(row['readiness']);
    final creation = opMap(row['creation']);
    creationState = opString(creation['state']);
    if (!connectCreationStates.contains(creationState)) {
      throw StateError('Unknown creation state');
    }
    creationLabel = opString(creation['label']);
    creationValue = opString(creation['value']);
    final dormancy = row['dormancy'];
    if (dormancy == null) {
      dormant = null;
      dormancyLabel = null;
      reviewDueLabel = null;
      reviewDueDisplay = null;
    } else {
      final d = opMap(dormancy);
      if (d['dormant'] is! bool) throw StateError('dormant must be bool');
      dormant = d['dormant'] as bool;
      dormancyLabel = opString(d['label']);
      reviewDueLabel = opString(d['review_due_label']);
      reviewDueDisplay = opString(d['review_due_display']);
    }
    final closure = row['closure'];
    if (closure == null) {
      closureReasons = const [];
      closureLabel = null;
      closureReasonLabels = const [];
    } else {
      final c = opMap(closure);
      closureReasons = opList(c['reasons']).map(opString).toList(growable: false);
      if (closureReasons.any((r) => !connectClosureReasons.contains(r))) {
        throw StateError('Unknown closure reason');
      }
      closureLabel = opString(c['label']);
      closureReasonLabels = opList(
        c['reason_labels'],
      ).map(opString).toList(growable: false);
      if (closureReasonLabels.length != closureReasons.length) {
        throw StateError('Closure labels mismatch');
      }
    }
    decisions = opList(
      row['decisions'],
    ).map(ConnectDecisionRow.fromResponse).toList(growable: false);
    decisionBlock = opString(row['decision_block']);
    if (!connectDecisionBlocks.contains(decisionBlock)) {
      throw StateError('Unknown decision block');
    }
    blockPresentation = row['decision_block_presentation'] == null
        ? null
        : ConnectOperatorText.fromResponse(row['decision_block_presentation']);
    if ((decisionBlock == 'none') != (blockPresentation == null)) {
      throw StateError('Block presentation mismatch');
    }
    actions = opList(
      row['actions'],
    ).map(ConnectOperatorAction.fromResponse).toList(growable: false);
    text = connectOperatorTexts(envelope);
  }
  late final String subjectRef, revision, subjectDisplay, status, statusLabel;
  late final ConnectOperatorText presentation;
  late final String? providerAccountLabel, providerAccountValue;
  late final ConnectReadinessRow? readiness;
  late final String creationState, creationLabel, creationValue;
  late final bool? dormant;
  late final String? dormancyLabel, reviewDueLabel, reviewDueDisplay;
  late final List<String> closureReasons, closureReasonLabels;
  late final String? closureLabel;
  late final List<ConnectDecisionRow> decisions;
  late final String decisionBlock;
  late final ConnectOperatorText? blockPresentation;
  late final List<ConnectOperatorAction> actions;
  late final SurfaceTextBundle text;
}

class ConnectOperatorReceipt {
  ConnectOperatorReceipt.fromResponse(Object? raw) {
    final envelope = opMap(raw);
    rejectPrivateOperator(envelope['data']);
    final row = opMap(envelope['data']);
    decisionRef = opString(row['decision_ref']);
    subjectRef = opString(row['subject_ref']);
    kind = opString(row['kind']);
    if (!connectDecisionKinds.contains(kind)) {
      throw StateError('Unknown receipt kind');
    }
    decidedDisplay = opString(row['decided_display']);
    presentation = ConnectOperatorText.fromResponse(row['presentation']);
  }
  late final String decisionRef, subjectRef, kind, decidedDisplay;
  late final ConnectOperatorText presentation;
}

class ConnectOperatorCommandRead {
  ConnectOperatorCommandRead.fromResponse(Object? raw) {
    final envelope = opMap(raw);
    final row = opMap(envelope['data']);
    commandId = opString(row['command_id']);
    if (row['state'] != 'recorded') throw StateError('Unknown command state');
    final result = opMap(row['result']);
    if (result['kind'] != 'operator_receipt') {
      throw StateError('Unknown command result');
    }
    receipt = ConnectOperatorReceipt.fromResponse({
      'data': result['receipt'],
      'text_bundles': envelope['text_bundles'],
    });
  }
  late final String commandId;
  late final ConnectOperatorReceipt receipt;
}
