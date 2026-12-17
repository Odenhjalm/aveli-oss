import 'dart:typed_data';

import 'package:dio/dio.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';

Map<String, Object?> _map(Object? value) {
  if (value is! Map) throw StateError('Invalid requirements object');
  return Map<String, Object?>.from(value);
}

String _string(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing requirements identity or text');
  }
  return value;
}

List<Object?> _list(Object? value) {
  if (value is! List) throw StateError('Invalid requirements list');
  return List<Object?>.from(value);
}

void _family(Map<String, Object?> value, String expected) {
  if (value['course_family_id'] != expected) {
    throw StateError('Requirements response belongs to another family');
  }
}

class StudioMaterialOption {
  StudioMaterialOption.fromResponse(Object? value)
    : ref = _string(_map(value)['ref']),
      presentation = SurfacePresentation.fromResponse(
        _map(value)['presentation'],
        requiredFields: const {'label'},
      );
  final String ref;
  final SurfacePresentation presentation;
  String get label => presentation.text('label');
}

class StudioRequirementAction {
  StudioRequirementAction.fromResponse(Object? value, String familyId)
    : kind = _string(_map(value)['kind']),
      target = Map.unmodifiable(_map(_map(value)['target'])),
      presentation = SurfacePresentation.fromResponse(
        _map(value)['presentation'],
        requiredFields: const {'label'},
      ) {
    _family(target, familyId);
    if (!const {
      'save_requirements_draft',
      'publish_requirements',
      'register_pdf_template',
    }.contains(kind)) {
      throw StateError('Unknown requirements action');
    }
  }
  final String kind;
  final Map<String, Object?> target;
  final SurfacePresentation presentation;
}

class StudioMaterialCatalog {
  StudioMaterialCatalog.fromResponse(Object? value, String familyId)
    : pdfs = List.unmodifiable(
        _list(
          _map(value)['pdf_template_options'],
        ).map(StudioMaterialOption.fromResponse),
      ),
      templates = List.unmodifiable(
        _list(
          _map(value)['reflection_template_options'],
        ).map(StudioMaterialOption.fromResponse),
      ),
      actions = List.unmodifiable(
        _list(
          _map(value)['registration_actions'],
        ).map((value) => StudioRequirementAction.fromResponse(value, familyId)),
      ) {
    if (pdfs.map((e) => e.ref).toSet().length != pdfs.length ||
        templates.map((e) => e.ref).toSet().length != templates.length) {
      throw StateError('Duplicate material option');
    }
  }
  final List<StudioMaterialOption> pdfs;
  final List<StudioMaterialOption> templates;
  final List<StudioRequirementAction> actions;
}

class StudioRequirementsVersion {
  StudioRequirementsVersion.fromResponse(Object? value, {required bool draft}) {
    final data = _map(value);
    ref = _string(data[draft ? 'revision' : 'requirements_version_ref']);
    final items = _list(data['requirements']).map(_map).toList();
    const kinds = ['subtests', 'final_exam', 'practice'];
    if (items.length != kinds.length ||
        List.generate(
          3,
          (i) => items[i]['requirement_type'] == kinds[i],
        ).contains(false)) {
      throw StateError('Unknown or reordered requirement types');
    }
    rows = List.unmodifiable(
      items.map(
        (e) => SurfacePresentation.fromResponse(
          e['presentation'],
          requiredFields: const {'title'},
        ),
      ),
    );
    final practice = items[2];
    policyBody = rows[2].text('qualification_policy_body');
    final policy = _map(practice['qualification_policy']);
    policyKind = _string(policy['kind']);
    if (!const {
      'qualified_recipients_or_teacher_v1',
      'legacy_recipient_count_v1',
      'teacher_set_recipient_count_v1',
    }.contains(policyKind)) {
      throw StateError('Unknown requirement policy');
    }
    if (policyKind == 'teacher_set_recipient_count_v1') {
      final count = policy['required_recipient_count'];
      if (count is! int || count < 1 || count > 10) {
        throw StateError('Invalid recipient count');
      }
      recipientCount = count;
    } else {
      recipientCount = null;
    }
    final rawMinutes = practice['required_duration_minutes'];
    if (rawMinutes is! int ||
        rawMinutes < 15 ||
        rawMinutes > 180 ||
        rawMinutes % 5 != 0) {
      throw StateError('Invalid requirement duration');
    }
    minutes = rawMinutes;
    method = _string(practice['method_text']);
    pdfRefs = List.unmodifiable(
      _list(practice['pdf_template_refs']).map(_string),
    );
    templateRef = _string(practice['reflection_template_ref']);
    final references = _map(data['reference_presentation']);
    pdfs = List.unmodifiable(
      _list(references['pdf_templates']).map(StudioMaterialOption.fromResponse),
    );
    template = StudioMaterialOption.fromResponse(
      references['reflection_template'],
    );
    if (template.ref != templateRef ||
        pdfRefs.length != pdfs.length ||
        List.generate(
          pdfRefs.length,
          (i) => pdfRefs[i] == pdfs[i].ref,
        ).contains(false)) {
      throw StateError('Material labels do not belong to the version');
    }
  }
  late final String ref;
  late final List<SurfacePresentation> rows;
  late final String policyKind;
  late final int? recipientCount;
  late final String policyBody;
  late final int minutes;
  late final String method;
  late final List<String> pdfRefs;
  late final String templateRef;
  late final List<StudioMaterialOption> pdfs;
  late final StudioMaterialOption template;
}

class StudioRequirementsRead {
  StudioRequirementsRead.fromResponse(Object? value, this.familyId) {
    final data = _map(value);
    _family(data, familyId);
    draft = data['draft'] == null
        ? null
        : StudioRequirementsVersion.fromResponse(data['draft'], draft: true);
    published = data['published'] == null
        ? null
        : StudioRequirementsVersion.fromResponse(
            data['published'],
            draft: false,
          );
    actions = List.unmodifiable(
      _list(
        data['actions'],
      ).map((e) => StudioRequirementAction.fromResponse(e, familyId)),
    );
    final seen = <String>{};
    for (final action in actions) {
      if (!seen.add(action.kind)) throw StateError('Duplicate action');
      if (action.kind == 'publish_requirements' &&
          (draft == null ||
              action.target['expected_draft_revision'] != draft!.ref)) {
        throw StateError('Publish action is not bound to the displayed draft');
      }
    }
    catalog = StudioMaterialCatalog.fromResponse(
      data['material_reference_catalog'],
      familyId,
    );
    presentation = SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'title', 'body'},
    );
    status = SurfacePresentation.fromResponse(
      data['status_presentation'],
      requiredFields: const {'body'},
    ).text('body');
    fields = Map.unmodifiable(
      _map(data['field_presentation']).map(
        (key, value) => MapEntry(
          key,
          SurfacePresentation.fromResponse(
            value,
            requiredFields: const {'label'},
          ).text('label'),
        ),
      ),
    );
    for (final key in const [
      'qualification_policy',
      'required_duration_minutes',
      'method_text',
      'pdf_template_refs',
      'reflection_template_ref',
    ]) {
      if (!fields.containsKey(key)) throw StateError('Missing field label');
    }
    text = SurfaceTextBundle.parseRequired(
      data['text_bundles'],
      bundleIds: const {'assessment.studio.v1'},
    );
    command = data['command'] == null
        ? null
        : Map.unmodifiable(_map(data['command']));
  }
  final String familyId;
  late final StudioRequirementsVersion? draft;
  late final StudioRequirementsVersion? published;
  late final List<StudioRequirementAction> actions;
  late final StudioMaterialCatalog catalog;
  late final SurfacePresentation presentation;
  late final String status;
  late final Map<String, String> fields;
  late final SurfaceTextBundle text;
  late final Map<String, Object?>? command;

  StudioRequirementAction? action(String kind) {
    for (final item in actions) {
      if (item.kind == kind) return item;
    }
    return null;
  }

  void requireReceipt(String commandId, String operation) {
    if (command?['id'] != commandId ||
        command?['action'] != operation ||
        command?['resolution'] !=
            (operation == 'save' ? 'saved' : 'published')) {
      throw StateError('Acknowledgement does not match the command');
    }
    _string(command?['draft_revision']);
    if (operation == 'publish') _string(command?['requirements_version_ref']);
    presentation.text('status');
  }
}

class StudioMaterialView {
  StudioMaterialView.fromResponse(Object? value, String familyId) {
    final data = _map(value);
    _family(data, familyId);
    catalog = StudioMaterialCatalog.fromResponse(
      data['material_reference_catalog'],
      familyId,
    );
    presentation = SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'title', 'body'},
    );
    final fields = _map(data['field_presentation']);
    filenameLabel = SurfacePresentation.fromResponse(
      fields['filename'],
      requiredFields: const {'label'},
    ).text('label');
    nameLabel = SurfacePresentation.fromResponse(
      fields['label'],
      requiredFields: const {'label'},
    ).text('label');
    text = SurfaceTextBundle.parseRequired(
      data['text_bundles'],
      bundleIds: const {'practice.material.v1'},
    );
  }
  late final StudioMaterialCatalog catalog;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
  late final String filenameLabel;
  late final String nameLabel;
}

class StudioPdfUpload {
  StudioPdfUpload.fromResponse(Object? value, this.familyId) {
    final data = _map(value);
    _family(data, familyId);
    mediaId = _string(data['media_asset_id']);
    state = _string(data['asset_state']);
    if (!const {
      'pending_upload',
      'uploaded',
      'processing',
      'ready',
      'failed',
    }.contains(state)) {
      throw StateError('Unknown upload state');
    }
    presentation = SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'title', 'body'},
    );
    actions = List.unmodifiable(_list(data['actions']).map(_map));
    final materialBase = '${_base(familyId)}/practice-materials';
    final assetBase =
        '$materialBase/pdf-uploads/${Uri.encodeComponent(mediaId)}';
    final allowedTargets = {
      'upload_bytes': ('PUT', '$assetBase/bytes'),
      'complete_upload': ('POST', '$assetBase/complete'),
      'read_upload_status': ('GET', assetBase),
      'register_ready_pdf': ('POST', '$materialBase/pdf-revisions'),
      'open_material_catalog': ('GET', materialBase),
    };
    final seen = <String>{};
    for (final action in actions) {
      final kind = _string(action['kind']);
      final expected = allowedTargets[kind];
      if (!seen.add(kind) || expected == null) {
        throw StateError('Unknown or duplicate upload action');
      }
      SurfacePresentation.fromResponse(
        action['presentation'],
        requiredFields: const {'label'},
      );
      final target = _map(action['target']);
      if (target['method'] != expected.$1 || target['href'] != expected.$2) {
        throw StateError('Upload action does not target its own asset');
      }
      _ownedEndpoint(_string(target['href']), familyId);
      if ((kind == 'upload_bytes' || kind == 'complete_upload') &&
              state != 'pending_upload' ||
          kind == 'register_ready_pdf' && state != 'ready' ||
          kind == 'open_material_catalog' && state != 'failed') {
        throw StateError('Upload action is incompatible with its state');
      }
    }
    final raw = data['transport'];
    transport = raw == null ? null : Map.unmodifiable(_map(raw));
    if (transport case final transport?) {
      if (state != 'pending_upload' ||
          transport['protocol'] != 'aveli_backend_put' ||
          transport['upload_method'] != 'PUT' ||
          transport['upload_endpoint'] != '$assetBase/bytes' ||
          transport['completion_endpoint'] != '$assetBase/complete' ||
          _map(transport['upload_headers'])['Content-Type'] !=
              'application/pdf') {
        throw StateError('Invalid private upload transport');
      }
      _ownedEndpoint(_string(transport['upload_endpoint']), familyId);
      _ownedEndpoint(_string(transport['completion_endpoint']), familyId);
    }
  }
  final String familyId;
  late final String mediaId;
  late final String state;
  late final SurfacePresentation presentation;
  late final List<Map<String, Object?>> actions;
  late final Map<String, Object?>? transport;

  Map<String, Object?>? action(String kind) {
    for (final action in actions) {
      if (action['kind'] == kind) return action;
    }
    return null;
  }

  String label(String kind) => SurfacePresentation.fromResponse(
    action(kind)?['presentation'],
    requiredFields: const {'label'},
  ).text('label');
}

String _base(String family) =>
    '/studio/course-families/${Uri.encodeComponent(family)}';

String _ownedEndpoint(String href, String family) {
  final uri = Uri.parse(href);
  if (uri.hasScheme ||
      uri.hasAuthority ||
      uri.hasQuery ||
      uri.hasFragment ||
      !(href == '${_base(family)}/practice-materials' ||
          href.startsWith('${_base(family)}/practice-materials/')) ||
      uri.pathSegments.any((s) => s == '..' || s == '.')) {
    throw StateError('Upload target is outside the authorized family');
  }
  return href;
}

class StudioDiplomaRequirementsRepository {
  StudioDiplomaRequirementsRepository({required Dio client}) : _client = client;
  final Dio _client;

  Future<T> _call<T>(Future<T> Function() operation) async {
    try {
      return await operation();
    } catch (error, stackTrace) {
      throw StudioAssessmentRefusal.fromError(error) ??
          AppFailure.from(error, stackTrace);
    }
  }

  Future<StudioRequirementsRead> fetch(String family) => _call(() async {
    final response = await _client.get<Object?>(
      '${_base(family)}/diploma-requirements',
    );
    return StudioRequirementsRead.fromResponse(response.data, family);
  });

  Future<StudioMaterialView> fetchMaterials(String family) => _call(() async {
    final response = await _client.get<Object?>(
      '${_base(family)}/practice-materials',
    );
    return StudioMaterialView.fromResponse(response.data, family);
  });

  Future<StudioRequirementsRead> save(
    String family,
    Map<String, Object?> body,
  ) => _call(() async {
    final response = await _client.put<Object?>(
      '${_base(family)}/diploma-requirements/draft',
      data: body,
    );
    final result = StudioRequirementsRead.fromResponse(response.data, family);
    result.requireReceipt(_string(body['command_id']), 'save');
    return result;
  });

  Future<StudioRequirementsRead> publish(
    String family, {
    required String revision,
    required String commandId,
  }) => _call(() async {
    final response = await _client.post<Object?>(
      '${_base(family)}/diploma-requirements/publish',
      data: {'command_id': commandId, 'expected_draft_revision': revision},
    );
    final result = StudioRequirementsRead.fromResponse(response.data, family);
    result.requireReceipt(commandId, 'publish');
    if (result.command?['draft_revision'] != revision) {
      throw StateError('Published a different draft');
    }
    return result;
  });

  Future<StudioPdfUpload> initializePdf(
    String family, {
    required String commandId,
    required String filename,
    required int size,
  }) => _call(() async {
    final response = await _client.post<Object?>(
      '${_base(family)}/practice-materials/pdf-uploads',
      data: {
        'command_id': commandId,
        'media_type': 'document',
        'filename': filename,
        'mime_type': 'application/pdf',
        'size_bytes': size,
      },
    );
    final data = _map(response.data);
    if (_map(data['command'])['id'] != commandId ||
        _map(data['command'])['action'] != 'initialize_pdf_upload') {
      throw StateError('Wrong upload acknowledgement');
    }
    return StudioPdfUpload.fromResponse(data, family);
  });

  Future<String> uploadBytes(
    StudioPdfUpload upload,
    Uint8List bytes,
  ) => _call(() async {
    final transport = upload.transport;
    if (transport == null || upload.action('upload_bytes') == null) {
      throw StateError('Upload is not admitted');
    }
    final response = await _client.put<Object?>(
      _ownedEndpoint(_string(transport['upload_endpoint']), upload.familyId),
      data: Stream.fromIterable([bytes]),
      options: Options(
        contentType: 'application/pdf',
        headers: {'Content-Length': bytes.length},
      ),
    );
    final data = _map(response.data);
    if (data['media_asset_id'] != upload.mediaId || data['uploaded'] != true) {
      throw StateError('Wrong upload byte acknowledgement');
    }
    return SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'status'},
    ).text('status');
  });

  Future<String> completePdf(StudioPdfUpload upload) => _call(() async {
    final action = upload.action('complete_upload');
    if (action == null) throw StateError('Completion is not admitted');
    final target = _map(action['target']);
    if (target['method'] != 'POST') throw StateError('Wrong completion method');
    final response = await _client.post<Object?>(
      _ownedEndpoint(_string(target['href']), upload.familyId),
      data: <String, Object?>{},
    );
    final data = _map(response.data);
    if (data['media_asset_id'] != upload.mediaId ||
        data['asset_state'] != 'uploaded') {
      throw StateError('Wrong completion acknowledgement');
    }
    return SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'status'},
    ).text('status');
  });

  Future<StudioPdfUpload> pdfStatus(StudioPdfUpload upload) => _call(() async {
    final response = await _client.get<Object?>(
      '${_base(upload.familyId)}/practice-materials/pdf-uploads/${Uri.encodeComponent(upload.mediaId)}',
    );
    final result = StudioPdfUpload.fromResponse(response.data, upload.familyId);
    if (result.mediaId != upload.mediaId) {
      throw StateError('Wrong upload status');
    }
    return result;
  });

  Future<String> registerPdf(
    StudioPdfUpload upload, {
    required String commandId,
    required String label,
  }) => _call(() async {
    final action = upload.action('register_ready_pdf');
    if (upload.state != 'ready' || action == null) {
      throw StateError('Only server-ready material can be registered');
    }
    final response = await _client.post<Object?>(
      _ownedEndpoint(_string(_map(action['target'])['href']), upload.familyId),
      data: {
        'command_id': commandId,
        'media_asset_id': upload.mediaId,
        'label': label,
      },
    );
    final data = _map(response.data);
    _family(data, upload.familyId);
    if (_map(data['command'])['id'] != commandId ||
        _map(data['command'])['action'] != 'register_pdf_template' ||
        !const {
          'registered',
          'existing',
        }.contains(_map(data['command'])['resolution']) ||
        StudioMaterialOption.fromResponse(data['pdf_template']).ref !=
            upload.mediaId) {
      throw StateError('Wrong material registration acknowledgement');
    }
    return SurfacePresentation.fromResponse(
      data['presentation'],
      requiredFields: const {'status'},
    ).text('status');
  });
}
