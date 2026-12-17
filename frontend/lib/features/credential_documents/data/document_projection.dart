import 'package:flutter/foundation.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';

@immutable
class CredentialDocument {
  const CredentialDocument({
    required this.revisionId,
    required this.revision,
    required this.templateId,
    required this.templateVersion,
    required this.templateSha256,
    required this.rendererVersion,
    required this.contentSha256,
    required this.filename,
    required this.media,
  });

  final String revisionId;
  final int revision;
  final String templateId;
  final String templateVersion;
  final String templateSha256;
  final String rendererVersion;
  final String contentSha256;
  final String filename;
  final DocumentMedia? media;

  factory CredentialDocument.fromResponse(Object? raw) {
    final d = _map(raw, 'document');
    _exact(d, {
      'revision_id',
      'revision',
      'template_id',
      'template_version',
      'template_sha256',
      'renderer_version',
      'content_sha256',
      'filename',
      'content_type',
      'media',
    });
    if (d['content_type'] != 'application/pdf' ||
        d['revision'] is! int ||
        (d['revision'] as int) < 1) {
      throw StateError('Invalid PDF document');
    }
    return CredentialDocument(
      revisionId: _text(d['revision_id']),
      revision: d['revision'] as int,
      templateId: _text(d['template_id']),
      templateVersion: _text(d['template_version']),
      templateSha256: _hash(d['template_sha256']),
      rendererVersion: _text(d['renderer_version']),
      contentSha256: _hash(d['content_sha256']),
      filename: _text(d['filename']),
      media: d['media'] == null ? null : DocumentMedia.fromResponse(d['media']),
    );
  }
}

@immutable
class DocumentMedia {
  const DocumentMedia({
    required this.mediaId,
    required this.state,
    required this.resolvedUrl,
  });
  final String mediaId;
  final String state;
  final String? resolvedUrl;

  factory DocumentMedia.fromResponse(Object? raw) {
    final d = _map(raw, 'media');
    _exact(d, {'media_id', 'state', 'resolved_url'});
    return DocumentMedia(
      mediaId: _text(d['media_id']),
      state: _text(d['state']),
      resolvedUrl: d['resolved_url'] == null ? null : _text(d['resolved_url']),
    );
  }
}

@immutable
class DocumentAction {
  const DocumentAction({
    required this.id,
    required this.label,
    required this.target,
  });
  final String id;
  final String label;
  final Map<String, Object?> target;
  static const learnerIds = {
    'confirm_name',
    'refresh',
    'retry',
    'save_pdf',
    'request_correction',
    'open_current',
    'back',
  };

  factory DocumentAction.fromResponse(Object? raw) {
    final d = _map(raw, 'action');
    _exact(d, {'action_id', 'label', 'target'});
    final id = _text(d['action_id']);
    if (!learnerIds.contains(id)) throw StateError('Unknown learner action');
    final target = _map(d['target'], 'action target');
    if (id == 'save_pdf') {
      _exact(target, {'kind', 'revision_id'});
      if (target['kind'] != 'document_revision') {
        throw StateError('Wrong file target');
      }
      _text(target['revision_id']);
    } else if (id == 'back') {
      _exact(target, {'kind'});
      if (target['kind'] != 'document_list') {
        throw StateError('Wrong list target');
      }
    } else {
      _exact(target, {'kind', 'credential_id'});
      if (target['kind'] != 'credential_document') {
        throw StateError('Wrong document target');
      }
      _text(target['credential_id']);
    }
    return DocumentAction(
      id: id,
      label: _text(d['label']),
      target: Map.unmodifiable(target),
    );
  }
}

@immutable
class DocumentProjection {
  const DocumentProjection({
    required this.credential,
    required this.status,
    required this.correctionStatus,
    required this.suggestedName,
    required this.currentName,
    required this.document,
    required this.presentation,
    required this.actions,
  });

  final CredentialSummary credential;
  final String status;
  final String correctionStatus;
  final String? suggestedName;
  final String? currentName;
  final CredentialDocument? document;
  final SurfacePresentation presentation;
  final List<DocumentAction> actions;
  static const states = {
    'needs_name',
    'preparing',
    'ready',
    'needs_review',
    'failed',
    'revoked',
    'superseded',
  };
  static const correctionStates = {
    'none',
    'pending',
    'approved',
    'rejected',
    'expired',
  };

  bool get canDisplayDocument =>
      credential.status == 'active' &&
      status == 'ready' &&
      document?.media?.state == 'ready' &&
      document?.media?.resolvedUrl != null;

  DocumentAction? action(String id) {
    if (!DocumentAction.learnerIds.contains(id)) return null;
    if (id == 'save_pdf' && !canDisplayDocument) return null;
    if (id == 'confirm_name' &&
        (status != 'needs_name' || credential.status != 'active')) {
      return null;
    }
    if (id == 'request_correction' &&
        (!canDisplayDocument ||
            correctionStatus == 'pending' ||
            correctionStatus == 'approved')) {
      return null;
    }
    if (id == 'open_current' &&
        (status != 'superseded' || credential.status != 'active')) {
      return null;
    }
    if (id == 'retry' &&
        (status != 'failed' || credential.status != 'active')) {
      return null;
    }
    if (id == 'refresh' && credential.status != 'active') return null;
    for (final a in actions) {
      if (a.id == id) return a;
    }
    return null;
  }

  factory DocumentProjection.fromResponse(Object? raw) {
    final d = _map(raw, 'document projection');
    _exact(d, {
      'credential',
      'document_status',
      'correction_status',
      'name_fields',
      'document',
      'presentation',
      'actions',
    });
    final status = _text(d['document_status']);
    final correction = _text(d['correction_status']);
    if (!states.contains(status) || !correctionStates.contains(correction)) {
      throw StateError('Unknown document state');
    }
    final names = _map(d['name_fields'], 'name fields');
    _exact(names, {'suggested_name', 'current_document_name'});
    if (status != 'needs_name' && names['suggested_name'] != null) {
      throw StateError('Suggested name outside confirmation');
    }
    if (d['actions'] is! List) throw StateError('Missing document actions');
    final actions = (d['actions'] as List)
        .map(DocumentAction.fromResponse)
        .toList();
    if (actions.map((a) => a.id).toSet().length != actions.length) {
      throw StateError('Duplicate document action');
    }
    final credential = CredentialSummary.fromResponse(d['credential']);
    final document = d['document'] == null
        ? null
        : CredentialDocument.fromResponse(d['document']);
    for (final a in actions) {
      if (a.target['credential_id'] != null &&
          a.target['credential_id'] != credential.credentialId) {
        throw StateError('Action targets another credential');
      }
      if (a.id == 'save_pdf' &&
          (document == null ||
              a.target['revision_id'] != document.revisionId)) {
        throw StateError('File action targets another revision');
      }
    }
    return DocumentProjection(
      credential: credential,
      status: status,
      correctionStatus: correction,
      suggestedName: _optionalName(names['suggested_name']),
      currentName: _optionalName(names['current_document_name']),
      document: document,
      presentation: SurfacePresentation.fromResponse(
        d['presentation'],
        requiredFields: {
          'heading',
          'open_label',
          'back_label',
          'name_label',
          'name_prompt',
          'correction_name_label',
          'correction_submit_label',
          'reason_typo_label',
          'reason_change_label',
          'name_error',
        },
      ),
      actions: List.unmodifiable(actions),
    );
  }
}

Map<String, Object?> _map(Object? raw, String label) {
  if (raw is! Map) throw StateError('Missing $label');
  return Map<String, Object?>.from(raw);
}

void _exact(Map<String, Object?> raw, Set<String> keys) {
  if (raw.keys.toSet().difference(keys).isNotEmpty ||
      keys.difference(raw.keys.toSet()).isNotEmpty) {
    throw StateError('Unexpected projection fields');
  }
}

String _text(Object? raw) {
  if (raw is! String ||
      raw.trim().isEmpty ||
      RegExp(r'\{[^{}]+\}').hasMatch(raw)) {
    throw StateError('Missing completed document text');
  }
  return raw;
}

String _hash(Object? raw) {
  final value = _text(raw);
  if (!RegExp(r'^[a-f0-9]{64}$').hasMatch(value)) {
    throw StateError('Invalid document digest');
  }
  return value;
}

String? _optionalName(Object? raw) => raw == null ? null : _text(raw);
