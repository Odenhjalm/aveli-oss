import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;

const connectMemberBundleId = 'connect.member.v1';
const connectStepStatuses = {
  'not_started',
  'creating',
  'creation_escalated',
  'onboarding_required',
  'action_required',
  'restricted',
  'verification_pending',
  'ready',
  'unknown',
  'application_rejected',
  'not_in_use',
  'stopped',
  'teacher',
  'closed',
};
const connectContexts = {
  'final_exam_result',
  'requirements_view',
  'diploma_view',
  'teacher_settings',
};
const connectActionKinds = {
  'prepare_teacher_account',
  'open_onboarding',
  'refresh_status',
  'request_closure',
  'withdraw_closure_request',
};

Map<String, Object?> connectMap(Object? value) {
  if (value is! Map) throw StateError('Missing connect object');
  return Map<String, Object?>.from(value);
}

String connectString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing connect string');
  }
  return value;
}

String? connectOptionalString(Object? value) {
  if (value == null) return null;
  return connectString(value);
}

List<Object?> connectList(Object? value) {
  if (value is! List) throw StateError('Missing connect list');
  return value.cast<Object?>();
}

final _template = RegExp(r'\{[^{}]+\}');

class ConnectText {
  ConnectText.fromResponse(
    Object? raw, {
    List<String> fields = const ['body'],
  }) {
    final row = connectMap(raw);
    final pendingRaw = row['pending_text_ids'];
    pendingTextIds = pendingRaw == null
        ? const {}
        : connectMap(pendingRaw).map((k, v) => MapEntry(k, connectString(v)));
    final values = <String, String?>{};
    for (final field in ['title', ...fields]) {
      final value = row[field];
      if (value == null) {
        if (field != 'title' && !pendingTextIds.containsKey(field)) {
          throw StateError('Missing connect text $field');
        }
        values[field] = null;
        continue;
      }
      final text = connectString(value);
      if (_template.hasMatch(text)) throw StateError('Unresolved connect text');
      values[field] = text;
    }
    for (final pendingField in pendingTextIds.keys) {
      if (values[pendingField] != null) {
        throw StateError('A delivered text cannot also be pending');
      }
    }
    title = values['title'];
    _values = values;
  }
  late final String? title;
  late final Map<String, String> pendingTextIds;
  late final Map<String, String?> _values;

  String? get body => _values['body'];
  String? get label => _values['label'];
  String? get confirmation => _values['confirmation'];
  String? field(String name) => _values[name];
  bool get pending => pendingTextIds.isNotEmpty;
  String? pendingIdFor(String field) => pendingTextIds[field];
}

class ConnectActionTarget {
  ConnectActionTarget.fromResponse(Object? raw, {required bool empty}) {
    final row = connectMap(raw);
    if (empty) {
      if (row.isNotEmpty) throw StateError('refresh_status carries no target');
      context = null;
      contextRef = null;
      return;
    }
    context = connectString(row['context']);
    if (!connectContexts.contains(context)) throw StateError('Unknown context');
    contextRef = connectString(row['context_ref']);
    if (row.keys.toSet().difference({'context', 'context_ref'}).isNotEmpty) {
      throw StateError('Target carries extra fields');
    }
  }
  late final String? context;
  late final String? contextRef;
}

class ConnectAction {
  ConnectAction.fromResponse(Object? raw) {
    final row = connectMap(raw);
    kind = connectString(row['kind']);
    if (!connectActionKinds.contains(kind)) {
      throw StateError('Unknown connect action');
    }
    presentation = ConnectText.fromResponse(
      row['presentation'],
      fields:
          const {'request_closure', 'prepare_teacher_account'}.contains(kind)
          ? const ['label', 'confirmation']
          : const ['label'],
    );
    target = ConnectActionTarget.fromResponse(
      row['target'],
      empty: kind == 'refresh_status',
    );
    if (row.keys.toSet().difference({
      'kind',
      'target',
      'presentation',
    }).isNotEmpty) {
      throw StateError('Action carries extra fields');
    }
  }
  late final String kind;
  late final ConnectText presentation;
  late final ConnectActionTarget target;

  bool get renderable =>
      presentation.label != null &&
      (!const {'request_closure', 'prepare_teacher_account'}.contains(kind) ||
          presentation.confirmation != null);
}

class ConnectObserved {
  ConnectObserved.fromResponse(Object? raw) {
    final row = connectMap(raw);
    label = connectString(row['label']);
    valueDisplay = connectString(row['value_display']);
  }
  late final String label, valueDisplay;
}

const _forbiddenMemberFields = {
  'url',
  'provider_account_id',
  'provider_account',
  'account_id',
  'email',
  'event_id',
  'signature',
  'tax_id',
  'tax_number',
};

void rejectForbiddenMemberFields(Object? value) {
  if (value is Map) {
    if (value.keys.any((k) => _forbiddenMemberFields.contains(k))) {
      throw StateError('Forbidden field in member projection');
    }
    for (final child in value.values) {
      rejectForbiddenMemberFields(child);
    }
  } else if (value is List) {
    for (final child in value) {
      rejectForbiddenMemberFields(child);
    }
  }
}

class ConnectAccountStep {
  const ConnectAccountStep._({
    required this.status,
    required this.presentation,
    required this.observed,
    required this.notices,
    required this.actions,
    this.webOnly = false,
  });

  factory ConnectAccountStep.fromResponse(Object? raw) {
    rejectForbiddenMemberFields(raw);
    final row = connectMap(raw);
    final status = connectString(row['status']);
    if (!connectStepStatuses.contains(status)) {
      throw StateError('Unknown step status');
    }
    final presentation = ConnectText.fromResponse(row['presentation']);
    if (presentation.title == null) throw StateError('Step without title');
    final actions = connectList(
      row['actions'],
    ).map(ConnectAction.fromResponse).toList(growable: false);
    if (actions.where((a) => a.kind == 'open_onboarding').length > 1) {
      throw StateError('At most one onboarding action');
    }
    if (row.keys.toSet().difference({
      'status',
      'presentation',
      'observed',
      'notices',
      'actions',
    }).isNotEmpty) {
      throw StateError('Step carries extra fields');
    }
    return ConnectAccountStep._(
      status: status,
      presentation: presentation,
      observed: row['observed'] == null
          ? null
          : ConnectObserved.fromResponse(row['observed']),
      notices: connectList(
        row['notices'],
      ).map((n) => ConnectText.fromResponse(n)).toList(growable: false),
      actions: actions,
    );
  }

  final String status;
  final ConnectText presentation;
  final ConnectObserved? observed;
  final List<ConnectText> notices;
  final List<ConnectAction> actions;

  final bool webOnly;

  bool get hasActions => actions.isNotEmpty;

  ConnectAction? action(String kind) {
    for (final a in actions) {
      if (a.kind == kind) return a;
    }
    return null;
  }

  ConnectAccountStep withoutExternalLink() {
    if (action('open_onboarding') == null) return this;
    return ConnectAccountStep._(
      status: status,
      presentation: presentation,
      observed: observed,
      notices: notices,
      actions: actions
          .where((a) => a.kind != 'open_onboarding')
          .toList(growable: false),
      webOnly: true,
    );
  }
}

class ConnectOnboardingLinkIssued {
  ConnectOnboardingLinkIssued.fromResponse(Object? raw) {
    final row = connectMap(raw);
    final value = connectString(row['url']);
    if (!value.startsWith('https://')) throw StateError('Link must be https');
    _url = value;
    presentation = ConnectText.fromResponse(row['presentation']);
  }
  String? _url;
  late final ConnectText presentation;

  String? takeUrl() {
    final value = _url;
    _url = null;
    return value;
  }

  @override
  String toString() => 'ConnectOnboardingLinkIssued(redacted)';
}

class ConnectCommandRead {
  ConnectCommandRead.fromResponse(Object? raw) {
    final row = connectMap(raw);
    commandId = connectString(row['command_id']);
    if (row['state'] != 'recorded') throw StateError('Unknown command state');
    presentation = ConnectText.fromResponse(row['presentation']);
    final result = connectMap(row['result']);
    kind = connectString(result['kind']);
    if (kind == 'account_step') {
      step = ConnectAccountStep.fromResponse(result['step']);
    } else if (kind == 'link_issued') {
      if (result.containsKey('url')) {
        throw StateError('A link is never re-read');
      }
      step = null;
    } else {
      throw StateError('Unknown command result');
    }
  }
  late final String commandId, kind;
  late final ConnectText presentation;
  late final ConnectAccountStep? step;
}

SurfaceTextBundle connectMemberTexts(Map<String, Object?> envelope) =>
    SurfaceTextBundle.parseRequired(
      envelope['text_bundles'],
      bundleIds: const {connectMemberBundleId},
    );

ConnectAccountStep? connectAccountFromPro(Object? account) =>
    account == null ? null : ConnectAccountStep.fromResponse(account);

class ConnectRefusal implements Exception {
  const ConnectRefusal({
    required this.code,
    required this.message,
    this.status,
  });
  final String code;
  final String message;
  final int? status;
  static ConnectRefusal? fromResponse(Object? data, int? status) {
    if (data is! Map || data['detail'] is! Map) return null;
    final detail = data['detail'] as Map;
    final code = detail['code'];
    final message = detail['message'];
    final facts = detail['facts'];
    if (code is! String ||
        message is! String ||
        message.trim().isEmpty ||
        facts is! Map ||
        _template.hasMatch(message)) {
      return null;
    }
    return ConnectRefusal(code: code, message: message, status: status);
  }
}

class ConnectSurfaceDark implements Exception {
  const ConnectSurfaceDark();
}

class ConnectUnknownOutcome implements Exception {
  const ConnectUnknownOutcome(this.commandId);
  final String commandId;
}
