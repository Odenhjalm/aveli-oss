import 'dart:async';
import 'dart:typed_data';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:aveli/features/studio/application/studio_diploma_requirements_provider.dart';
import 'package:aveli/features/studio/data/studio_diploma_requirements.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';

class StudioPdfCandidate {
  const StudioPdfCandidate({
    required this.name,
    required this.size,
    required this.readBytes,
  });
  final String name;
  final int size;
  final Future<Uint8List> Function() readBytes;
}

Future<StudioPdfCandidate?> _choosePdf() async {
  final file = await openFile(
    acceptedTypeGroups: const [
      XTypeGroup(extensions: ['pdf'], mimeTypes: ['application/pdf']),
    ],
  );
  if (file == null) return null;
  return StudioPdfCandidate(
    name: file.name,
    size: await file.length(),
    readBytes: file.readAsBytes,
  );
}

class StudioDiplomaRequirementsPanel extends ConsumerStatefulWidget {
  const StudioDiplomaRequirementsPanel({
    super.key,
    required this.familyId,
    required this.bootstrapText,
    this.parentBusy = false,
    this.onCommitted,
    this.choosePdf = _choosePdf,
  });
  final String familyId;
  final SurfaceTextBundle bootstrapText;
  final bool parentBusy;
  final VoidCallback? onCommitted;
  final Future<StudioPdfCandidate?> Function() choosePdf;

  @override
  ConsumerState<StudioDiplomaRequirementsPanel> createState() =>
      _StudioDiplomaRequirementsPanelState();
}

class _StudioDiplomaRequirementsPanelState
    extends ConsumerState<StudioDiplomaRequirementsPanel> {
  final _minutes = TextEditingController();
  final _recipients = TextEditingController();
  static const _defaultRecipients = 3;
  final _method = TextEditingController();
  final _label = TextEditingController();
  StudioRequirementsRead? _data;
  StudioMaterialView? _materials;
  StudioPdfUpload? _upload;
  StudioPdfCandidate? _file;
  String? _template;
  final _pdfs = <String>{};
  bool _loading = true, _working = false, _dirty = false;
  bool _bytesReceived = false, _completed = false, _needsRefresh = false;
  Object? _readError, _writeError;
  String? _status, _uploadStatus, _versionConflict;
  String? _saveId, _publishId, _initId, _registerId;
  int _epoch = 0;
  late String? _session;

  StudioDiplomaRequirementsRepository get _repository =>
      ref.read(studioDiplomaRequirementsRepositoryProvider);
  SurfaceTextBundle get _text => _data?.text ?? widget.bootstrapText;
  bool get _busy => widget.parentBusy || _working || _loading || _needsRefresh;
  bool _current(int epoch, String family, String? session) =>
      mounted &&
      epoch == _epoch &&
      family == widget.familyId &&
      session == _session;

  @override
  void initState() {
    super.initState();
    _session = ref.read(authSessionScopeProvider).cacheKey;
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant StudioDiplomaRequirementsPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.familyId != widget.familyId) _reset();
  }

  void _reset() {
    _epoch++;
    _data = null;
    _materials = null;
    _file = null;
    _upload = null;
    _status = null;
    _versionConflict = null;
    _uploadStatus = null;
    _readError = null;
    _writeError = null;
    _saveId = _publishId = _initId = _registerId = null;
    _loading = true;
    _working = _dirty = _bytesReceived = _completed = _needsRefresh = false;
    _minutes.clear();
    _recipients.text = '$_defaultRecipients';
    _method.clear();
    _label.clear();
    _template = null;
    _pdfs.clear();
    unawaited(_load());
  }

  @override
  void dispose() {
    _epoch++;
    _minutes.dispose();
    _recipients.dispose();
    _method.dispose();
    _label.dispose();
    super.dispose();
  }

  void _adopt(StudioRequirementsRead data) {
    _data = data;
    final version = data.draft ?? data.published;
    _minutes.text = version?.minutes.toString() ?? '';
    _recipients.text = (version?.recipientCount ?? _defaultRecipients)
        .toString();
    _method.text = version?.method ?? '';
    _template = version?.templateRef;
    _pdfs
      ..clear()
      ..addAll(version?.pdfRefs ?? []);
    _dirty = false;
    _saveId = _publishId = null;
  }

  Future<void> _load() async {
    final epoch = ++_epoch, family = widget.familyId, session = _session;
    if (mounted) {
      setState(() {
        _loading = true;
        _readError = null;
      });
    }
    final repository = _repository;
    try {
      final result = await Future.wait<Object>([
        repository.fetch(family),
        repository.fetchMaterials(family),
      ]);
      if (!_current(epoch, family, session)) return;
      setState(() {
        _adopt(result[0] as StudioRequirementsRead);
        _materials = result[1] as StudioMaterialView;
        _loading = false;
        _needsRefresh = false;
        _versionConflict = null;
        _writeError = null;
        _status = null;
      });
    } catch (error) {
      if (!_current(epoch, family, session)) return;
      setState(() {
        _loading = false;
        _readError = error;
      });
    }
  }

  void _changed() => setState(() {
    _dirty = true;
    _status = null;
    _writeError = null;
    _saveId = _publishId = null;
  });

  bool get _teacherSetsNumber =>
      _data?.fields.containsKey('required_recipient_count') ?? false;

  bool get _validMinutes {
    final n = int.tryParse(_minutes.text);
    return n != null && n >= 15 && n <= 180 && n % 5 == 0;
  }

  bool get _validRecipients {
    final n = int.tryParse(_recipients.text);
    return n != null && n >= 1 && n <= 10;
  }

  bool get _valid {
    final data = _data;
    return data != null &&
        (!_teacherSetsNumber || _validRecipients) &&
        _validMinutes &&
        _method.text.trim().isNotEmpty &&
        data.catalog.templates.any((item) => item.ref == _template) &&
        _pdfs.every((id) => data.catalog.pdfs.any((item) => item.ref == id));
  }

  Future<void> _save() async {
    if (_busy || !_valid || _data?.action('save_requirements_draft') == null) {
      return;
    }
    final epoch = _epoch, family = widget.familyId, session = _session;
    final id = _saveId ??= const Uuid().v4();
    final body = <String, Object?>{
      'command_id': id,
      'expected_draft_revision': _data!.draft?.ref,
      'requirements': [
        {'requirement_type': 'subtests'},
        {'requirement_type': 'final_exam'},
        {
          'requirement_type': 'practice',
          'qualification_policy': _teacherSetsNumber
              ? {
                  'kind': 'teacher_set_recipient_count_v1',
                  'required_recipient_count': int.parse(_recipients.text),
                }
              : {'kind': 'qualified_recipients_or_teacher_v1'},
          'required_duration_minutes': int.parse(_minutes.text),
          'method_text': _method.text,
          'pdf_template_refs': _pdfs.toList(),
          'reflection_template_ref': _template,
        },
      ],
    };
    setState(() {
      _working = true;
      _writeError = null;
      _status = null;
    });
    try {
      final result = await _repository.save(family, body);
      if (!_current(epoch, family, session)) return;
      setState(() {
        _adopt(result);
        _status = result.presentation.text('status');
      });
      widget.onCommitted?.call();
    } catch (error) {
      if (_current(epoch, family, session)) {
        setState(() {
          _writeError = error;
          _needsRefresh = true;
        });
      }
    } finally {
      if (_current(epoch, family, session)) setState(() => _working = false);
    }
  }

  Future<void> _publish() async {
    final action = _data?.action('publish_requirements');
    if (_busy || _dirty || action == null) return;
    final epoch = _epoch, family = widget.familyId, session = _session;
    final id = _publishId ??= const Uuid().v4();
    setState(() {
      _working = true;
      _writeError = null;
      _status = null;
    });
    try {
      final result = await _repository.publish(
        family,
        revision: action.target['expected_draft_revision']! as String,
        commandId: id,
      );
      if (!_current(epoch, family, session)) return;
      setState(() {
        _adopt(result);
        _status = result.presentation.text('status');
      });
      widget.onCommitted?.call();
    } catch (error) {
      if (_current(epoch, family, session)) {
        setState(() {
          _writeError = error;
          _needsRefresh = true;
        });
      }
    } finally {
      if (_current(epoch, family, session)) setState(() => _working = false);
    }
  }

  Future<void> _choose() async {
    if (_busy) return;
    final epoch = _epoch, family = widget.familyId, session = _session;
    final repository = _repository;
    setState(() {
      _working = true;
      _writeError = null;
    });
    try {
      final file = await widget.choosePdf();
      if (file == null || !_current(epoch, family, session)) return;
      final id = const Uuid().v4();
      _initId = id;
      final upload = await repository.initializePdf(
        family,
        commandId: id,
        filename: file.name,
        size: file.size,
      );
      if (!_current(epoch, family, session) || _initId != id) return;
      setState(() {
        _file = file;
        _upload = upload;
        _bytesReceived = _completed = false;
        _uploadStatus = null;
        _registerId = null;
        _label.clear();
      });
    } catch (error) {
      if (_current(epoch, family, session)) setState(() => _writeError = error);
    } finally {
      if (_current(epoch, family, session)) setState(() => _working = false);
    }
  }

  Future<void> _uploadAction(String kind) async {
    final upload = _upload;
    if (_busy || upload == null || upload.action(kind) == null) return;
    final epoch = _epoch, family = widget.familyId, session = _session;
    final repository = _repository;
    setState(() {
      _working = true;
      _writeError = null;
    });
    try {
      if (kind == 'upload_bytes') {
        final bytes = await _file!.readBytes();
        if (!_current(epoch, family, session)) return;
        final message = await repository.uploadBytes(upload, bytes);
        if (!_current(epoch, family, session)) return;
        setState(() {
          _bytesReceived = true;
          _uploadStatus = message;
        });
      } else if (kind == 'complete_upload') {
        final message = await repository.completePdf(upload);
        if (!_current(epoch, family, session)) return;
        setState(() {
          _completed = true;
          _uploadStatus = message;
        });
      } else if (kind == 'read_upload_status') {
        final result = await repository.pdfStatus(upload);
        if (!_current(epoch, family, session)) return;
        setState(() {
          _upload = result;
          _uploadStatus = null;
        });
      } else if (kind == 'register_ready_pdf') {
        final id = _registerId ??= const Uuid().v4();
        final message = await repository.registerPdf(
          upload,
          commandId: id,
          label: _label.text,
        );
        if (!_current(epoch, family, session)) return;
        final result = await repository.fetch(family);
        if (!_current(epoch, family, session)) return;
        setState(() {
          if (_data?.draft?.ref != result.draft?.ref ||
              _data?.published?.ref != result.published?.ref) {
            _needsRefresh = true;
            _versionConflict = _text.text(
              'assessment.studio.requirements.changed',
            );
          } else {
            _data = result;
          }
          _upload = null;
          _file = null;
          _uploadStatus = message;
        });
      } else if (kind == 'open_material_catalog') {
        _working = false;
        await _load();
      }
    } catch (error) {
      if (_current(epoch, family, session)) setState(() => _writeError = error);
    } finally {
      if (_current(epoch, family, session)) setState(() => _working = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<String?>(
      authSessionScopeProvider.select((scope) => scope.cacheKey),
      (previous, next) {
        if (next != _session) {
          setState(() {
            _session = next;
            _reset();
          });
        }
      },
    );
    final data = _data;
    if (_loading || _readError != null || data == null) {
      return StudioAsyncState(
        loading: _loading,
        error: _readError,
        text: widget.bootstrapText,
        retryRefusals: true,
        onRetry: () => unawaited(_load()),
      );
    }
    final editable = !_busy && data.action('save_requirements_draft') != null;
    final version = data.draft ?? data.published;
    final textTheme = Theme.of(context).textTheme;
    return Card(
      key: const ValueKey('studio-diploma-requirements'),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(data.presentation.text('title'), style: textTheme.titleLarge),
            const SizedBox(height: 8),
            Text(data.presentation.text('body')),
            const SizedBox(height: 12),
            Text(
              data.status,
              key: const ValueKey('requirements-current-state'),
              style: textTheme.titleSmall,
            ),
            if (data.published case final published?) ...[
              const SizedBox(height: 12),
              ExpansionTile(
                key: ValueKey('requirements-published-${published.ref}'),
                tilePadding: EdgeInsets.zero,
                title: Text(
                  _text.text('assessment.studio.requirements.state.published'),
                ),
                children: [
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final row in published.rows)
                          Text(row.text('title'), style: textTheme.titleSmall),
                        Text(
                          published.policyBody,
                          key: const ValueKey('requirements-published-policy'),
                        ),
                        Text(data.fields['required_duration_minutes']!),
                        Text('${published.minutes}'),
                        Text(data.fields['method_text']!),
                        Text(published.method),
                        Text(data.fields['pdf_template_refs']!),
                        for (final pdf in published.pdfs) Text(pdf.label),
                        Text(data.fields['reflection_template_ref']!),
                        Text(published.template.label),
                      ],
                    ),
                  ),
                ],
              ),
            ],
            const SizedBox(height: 16),
            for (final kind in const ['subtests', 'final_exam', 'practice'])
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Text(
                  _text.text('assessment.studio.requirements.row.$kind'),
                  style: textTheme.titleSmall,
                ),
              ),
            Text(
              data.fields['qualification_policy']!,
              style: textTheme.labelLarge,
            ),
            if (version != null)
              Text(
                version.policyBody,
                key: const ValueKey('requirements-editor-policy'),
              ),
            const SizedBox(height: 12),
            if (_teacherSetsNumber) ...[
              TextField(
                key: const ValueKey('requirements-recipient-count'),
                controller: _recipients,
                enabled: editable,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: data.fields['required_recipient_count'],
                  helperText: _text.textOrNull(
                    'assessment.studio.requirements.help.recipients',
                  ),
                  errorText: _validRecipients
                      ? null
                      : _text.textOrNull(
                          'assessment.studio.requirements.help.recipients',
                        ),
                ),
                onChanged: (_) => _changed(),
              ),
              const SizedBox(height: 12),
            ],
            TextField(
              key: const ValueKey('requirements-duration'),
              controller: _minutes,
              enabled: editable,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(
                labelText: data.fields['required_duration_minutes'],
                helperText: _text.textOrNull(
                  'assessment.studio.requirements.help.duration',
                ),
                errorText: _minutes.text.isEmpty || _validMinutes
                    ? null
                    : _text.textOrNull(
                        'assessment.studio.requirements.help.duration',
                      ),
              ),
              onChanged: (_) => _changed(),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const ValueKey('requirements-method'),
              controller: _method,
              enabled: editable,
              minLines: 3,
              maxLines: 8,
              decoration: InputDecoration(
                labelText: data.fields['method_text'],
              ),
              onChanged: (_) => _changed(),
            ),
            const SizedBox(height: 12),
            Text(
              data.fields['pdf_template_refs']!,
              style: textTheme.labelLarge,
            ),
            for (final option in data.catalog.pdfs)
              CheckboxListTile(
                key: ValueKey('requirements-pdf-${option.ref}'),
                contentPadding: EdgeInsets.zero,
                value: _pdfs.contains(option.ref),
                title: Text(option.label),
                onChanged: editable
                    ? (checked) {
                        if (checked == true) {
                          _pdfs.add(option.ref);
                        } else {
                          _pdfs.remove(option.ref);
                        }
                        _changed();
                      }
                    : null,
              ),
            DropdownButtonFormField<String>(
              key: ValueKey(
                'requirements-template-${data.familyId}-${data.draft?.ref}-${data.published?.ref}',
              ),
              initialValue:
                  data.catalog.templates.any((e) => e.ref == _template)
                  ? _template
                  : null,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: data.fields['reflection_template_ref'],
              ),
              items: [
                for (final option in data.catalog.templates)
                  DropdownMenuItem(
                    value: option.ref,
                    child: Text(option.label, overflow: TextOverflow.ellipsis),
                  ),
              ],
              onChanged: editable
                  ? (value) {
                      _template = value;
                      _changed();
                    }
                  : null,
            ),
            const SizedBox(height: 16),
            if (editable && !_valid)
              Column(
                key: const ValueKey('requirements-missing-fields'),
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final key in [
                    if (_teacherSetsNumber && !_validRecipients) 'recipients',
                    if (!_validMinutes) 'duration',
                    if (_method.text.trim().isEmpty) 'method',
                    if (!data.catalog.templates.any((e) => e.ref == _template))
                      data.catalog.templates.isEmpty
                          ? 'material_missing'
                          : 'reflection',
                  ])
                    if (_text.textOrNull(
                          'assessment.studio.requirements.help.$key',
                        )
                        case final message?)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Text(message),
                      ),
                ],
              ),
            Wrap(
              spacing: 12,
              runSpacing: 8,
              children: [
                if (data.action('save_requirements_draft') case final save?)
                  FilledButton(
                    key: const ValueKey('requirements-save'),
                    style: assessmentFilledButtonStyle(),
                    onPressed: editable && _valid ? _save : null,
                    child: Text(save.presentation.text('label')),
                  ),
                if (data.action('publish_requirements') case final publish?)
                  FilledButton(
                    key: const ValueKey('requirements-publish'),
                    style: assessmentFilledButtonStyle(),
                    onPressed: !_busy && !_dirty ? _publish : null,
                    child: Text(publish.presentation.text('label')),
                  ),
                TextButton(
                  key: const ValueKey('requirements-refresh'),
                  onPressed: _working ? null : () => unawaited(_load()),
                  child: Text(_text.text('assessment.studio.refresh')),
                ),
              ],
            ),
            if (_status case final status?)
              Text(status, key: const ValueKey('requirements-command-receipt')),
            if (_versionConflict case final message?)
              Text(
                message,
                key: const ValueKey('requirements-version-conflict'),
              ),
            if (_writeError case final error?)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Text(
                  studioCommandFailure(error, _text),
                  key: const ValueKey('requirements-command-error'),
                ),
              ),
            if (_materials case final materials?) ...[
              const Divider(height: 32),
              Text(
                materials.presentation.text('title'),
                style: textTheme.titleMedium,
              ),
              Text(materials.presentation.text('body')),
              for (final action in data.catalog.actions)
                TextButton.icon(
                  key: const ValueKey('requirements-add-pdf'),
                  onPressed: _busy ? null : _choose,
                  icon: const Icon(Icons.upload_file),
                  label: Text(action.presentation.text('label')),
                ),
              if (_upload case final upload?) ...[
                Text(
                  upload.presentation.text('body'),
                  key: const ValueKey('requirements-upload-state'),
                ),
                TextField(
                  key: const ValueKey('requirements-pdf-label'),
                  controller: _label,
                  enabled: !_busy,
                  decoration: InputDecoration(labelText: materials.nameLabel),
                  onChanged: (_) => setState(() {
                    _registerId = null;
                  }),
                ),
                Wrap(
                  spacing: 8,
                  children: [
                    for (final kind in const [
                      'upload_bytes',
                      'complete_upload',
                      'read_upload_status',
                      'register_ready_pdf',
                      'open_material_catalog',
                    ])
                      if (upload.action(kind) != null &&
                          (kind != 'upload_bytes' || !_bytesReceived) &&
                          (kind != 'complete_upload' ||
                              (_bytesReceived && !_completed)))
                        TextButton(
                          key: ValueKey('requirements-$kind'),
                          onPressed:
                              _busy ||
                                  (kind == 'register_ready_pdf' &&
                                      _label.text.trim().isEmpty)
                              ? null
                              : () => unawaited(_uploadAction(kind)),
                          child: Text(upload.label(kind)),
                        ),
                  ],
                ),
              ],
              if (_uploadStatus case final status?)
                Text(
                  status,
                  key: const ValueKey('requirements-upload-receipt'),
                ),
            ],
          ],
        ),
      ),
    );
  }
}
