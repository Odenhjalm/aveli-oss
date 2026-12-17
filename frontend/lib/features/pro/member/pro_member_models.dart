import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/connect/member/connect_account_models.dart';
import '../operator/pro_operator_models.dart'
    show proMap, proString, proOptionalString, proList, proStatusCodes;
export '../operator/pro_operator_models.dart'
    show ProRefusal, ProSurfaceDark, ProUnknownOutcome;

const proDiplomaView = 'diploma_view';

void _closed(Map<String, Object?> row, Set<String> keys) {
  if (row.keys.toSet().difference(keys).isNotEmpty) {
    throw StateError('Unexpected Pro member field');
  }
}

class ProMemberText {
  ProMemberText(Object? raw, Set<String> delivered) {
    final row = proMap(raw);
    _closed(row, {'body', 'title'});
    body = proString(row['body']);
    title = proOptionalString(row['title']);
    if ([
      body,
      title,
    ].whereType<String>().any((v) => RegExp(r'\{[^{}]+\}').hasMatch(v))) {
      throw StateError('Unresolved Pro text');
    }
    ready =
        delivered.contains(body) &&
        (title == null || delivered.contains(title));
  }
  late final String body;
  late final String? title;
  late final bool ready;
}

class ProMemberAction {
  ProMemberAction(Object? raw, Set<String> delivered) {
    final row = proMap(raw);
    _closed(row, {'kind', 'target', 'presentation', 'acceptance'});
    kind = proString(row['kind']);
    if (!{
      'answer_yes',
      'answer_no',
      'view_application_terms',
      'submit_application',
    }.contains(kind)) {
      throw StateError('Unknown Pro member action');
    }
    target = proMap(row['target']);
    final presentation = proMap(row['presentation']);
    _closed(presentation, {'label', 'consequence'});
    label = proString(presentation['label']);
    consequence = proOptionalString(presentation['consequence']);
    acceptanceLabel = null;
    if (kind == 'view_application_terms') {
      _closed(target, {});
    } else if (kind == 'submit_application') {
      _closed(target, {
        'source',
        'application_ref',
        'terms_version_ref',
        'document_sha256',
      });
      for (final field in const [
        'source',
        'application_ref',
        'terms_version_ref',
        'document_sha256',
      ]) {
        proString(target[field]);
      }
      if (target['source'] != proDiplomaView ||
          !RegExp(
            r'^[0-9a-f]{64}$',
          ).hasMatch(proString(target['document_sha256']))) {
        throw StateError('Invalid terms target');
      }
      final acceptance = proMap(row['acceptance']);
      _closed(acceptance, {'control', 'default_checked', 'label'});
      if (acceptance['control'] != 'checkbox' ||
          acceptance['default_checked'] != false) {
        throw StateError('Invalid consent');
      }
      acceptanceLabel = proString(acceptance['label']);
    } else {
      _closed(target, {'source'});
      if (target['source'] != proDiplomaView || consequence == null) {
        throw StateError('Invalid answer action');
      }
    }
    ready =
        delivered.contains(label) &&
        (consequence == null || delivered.contains(consequence)) &&
        (acceptanceLabel == null || delivered.contains(acceptanceLabel));
  }
  late final String kind, label;
  late final String? consequence;
  late String? acceptanceLabel;
  late final Map<String, Object?> target;
  late final bool ready;
}

class ProMemberQuestion {
  ProMemberQuestion(Object? raw, Set<String> delivered) {
    final row = proMap(raw);
    _closed(row, {
      'presentation_ref',
      'acknowledgement_required',
      'anchor',
      'question',
      'info',
    });
    presentationRef = proOptionalString(row['presentation_ref']);
    if (row['acknowledgement_required'] is! bool) {
      throw StateError('Missing acknowledgement flag');
    }
    acknowledgementRequired = row['acknowledgement_required'] as bool;
    anchor = proMap(row['anchor']);
    _closed(anchor, {'kind', 'attempt_id'});
    if (anchor['kind'] != 'diploma') {
      throw StateError('Unknown presentation anchor');
    }
    proString(anchor['attempt_id']);
    question = ProMemberText(row['question'], delivered);
    info = proList(
      row['info'],
    ).map((r) => ProMemberText(r, delivered)).toList(growable: false);
  }
  late final String? presentationRef;
  late final bool acknowledgementRequired;
  late final Map<String, Object?> anchor;
  late final ProMemberText question;
  late final List<ProMemberText> info;
  bool get ready => question.ready && info.every((r) => r.ready);
}

class ProMemberRight {
  ProMemberRight(Object? raw, Set<String> delivered) {
    final row = proMap(raw);
    _closed(row, {
      'course_family_id',
      'family_title',
      'state',
      'effect',
      'presentation',
    });
    familyRef = proString(row['course_family_id']);
    familyTitle = proString(row['family_title']);
    if (!{'saved', 'ended'}.contains(row['state']) ||
        !{
          'effective',
          'paused_membership',
          'paused_status',
          'teacher_excluded',
          'ended_credential_revoked',
        }.contains(row['effect'])) {
      throw StateError('Unknown Pro family right');
    }
    presentation = ProMemberText(row['presentation'], delivered);
  }
  late final String familyRef, familyTitle;
  late final ProMemberText presentation;
}

class ProMemberProjection {
  ProMemberProjection.fromResponse(Object? raw) {
    final envelope = proMap(raw);
    texts = SurfaceTextBundle.parseRequired(
      envelope['text_bundles'],
      bundleIds: const {'pro.member.v1'},
    );
    final delivered = <String>{};
    for (final bundle in proList(envelope['text_bundles'])) {
      final b = proMap(bundle);
      if (b['bundle_id'] == 'pro.member.v1') {
        delivered.addAll(proMap(b['texts']).values.map(proString));
      }
    }
    final row = proMap(envelope['data']);
    _closed(row, {
      'status',
      'application_ref',
      'question',
      'presentation',
      'notices',
      'change_info',
      'family_rights',
      'actions',
      'account',
    });
    status = proString(row['status']);
    if (!proStatusCodes.contains(status)) {
      throw StateError('Unknown Pro member status');
    }
    applicationRef = proOptionalString(row['application_ref']);
    presentation = ProMemberText(row['presentation'], delivered);
    question = row['question'] == null
        ? null
        : ProMemberQuestion(row['question'], delivered);
    notices = proList(
      row['notices'],
    ).map((r) => ProMemberText(r, delivered)).toList(growable: false);
    changeInfo = row['change_info'] == null
        ? null
        : proList(
            row['change_info'],
          ).map((r) => ProMemberText(r, delivered)).toList(growable: false);
    rights = proList(
      row['family_rights'],
    ).map((r) => ProMemberRight(r, delivered)).toList(growable: false);
    actions = proList(
      row['actions'],
    ).map((r) => ProMemberAction(r, delivered)).toList(growable: false);
    account = null;
    accountTexts = SurfaceTextBundle.empty;
    accountInvalid = false;
    if (row['account'] != null) {
      try {
        account = connectAccountFromPro(row['account']);
        accountTexts = connectMemberTexts(envelope);
      } on StateError {
        accountInvalid = true;
      }
    }
  }
  late final String status;
  late final String? applicationRef;
  late final SurfaceTextBundle texts;
  late final ProMemberText presentation;
  late final ProMemberQuestion? question;
  late final List<ProMemberText> notices;
  late final List<ProMemberText>? changeInfo;
  late final List<ProMemberRight> rights;
  late final List<ProMemberAction> actions;
  late ConnectAccountStep? account;
  late SurfaceTextBundle accountTexts;
  late bool accountInvalid;
  bool get offerReady =>
      (question?.ready ?? true) && (changeInfo?.every((r) => r.ready) ?? true);
  bool get questionReady =>
      question != null && offerReady && actions.every((a) => a.ready);
}

class ProMemberTerms {
  ProMemberTerms.fromResponse(Object? raw) {
    final row = proMap(proMap(raw)['data']);
    _closed(row, {'terms_version_ref', 'document_sha256', 'presentation'});
    version = proString(row['terms_version_ref']);
    digest = proString(row['document_sha256']);
    body = proString(proMap(row['presentation'])['body']);
    if (!RegExp(r'^[0-9a-f]{64}$').hasMatch(digest) ||
        RegExp(r'\{[^{}]+\}').hasMatch(body)) {
      throw StateError('Invalid terms');
    }
  }
  late final String version, digest, body;
  bool binds(ProMemberAction action) =>
      action.target['terms_version_ref'] == version &&
      action.target['document_sha256'] == digest;
}
