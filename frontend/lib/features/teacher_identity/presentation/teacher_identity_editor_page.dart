import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:mime/mime.dart';

import 'package:aveli/features/teacher_identity/application/teacher_identity_providers.dart';
import 'package:aveli/features/teacher_identity/data/teacher_identity_repository.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class TeacherIdentityEditorPage extends ConsumerStatefulWidget {
  const TeacherIdentityEditorPage({super.key});

  @override
  ConsumerState<TeacherIdentityEditorPage> createState() =>
      _TeacherIdentityEditorPageState();
}

class _TeacherIdentityEditorPageState
    extends ConsumerState<TeacherIdentityEditorPage> {
  final _shortBioController = TextEditingController();
  final _newTitleController = TextEditingController();
  final _newBodyController = TextEditingController();
  final _mediaTitleController = TextEditingController();
  final _mediaCaptionController = TextEditingController();
  String? _loadedTeacherId;
  String _selectedMediaType = 'image';
  bool _published = false;
  bool _saving = false;
  double? _uploadProgress;

  @override
  void dispose() {
    _shortBioController.dispose();
    _newTitleController.dispose();
    _newBodyController.dispose();
    _mediaTitleController.dispose();
    _mediaCaptionController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final asyncProfile = ref.watch(teacherIdentityEditorProvider);
    return asyncProfile.when(
      loading: () => const AppScaffold(
        title: 'Lärarprofil',
        logoSize: 0,
        body: Center(child: CircularProgressIndicator()),
      ),
      error: (error, _) => const AppScaffold(
        title: 'Lärarprofil',
        logoSize: 0,
        body: Center(child: Text('Lärarprofilen kunde inte laddas.')),
      ),
      data: (profile) {
        _syncForm(profile);
        return AppScaffold(
          title: 'Lärarprofil',
          logoSize: 0,
          maxContentWidth: 920,
          body: ListView(
            children: [
              _ProfileSettingsCard(
                shortBioController: _shortBioController,
                published: _published,
                saving: _saving,
                onPublishedChanged: (value) {
                  setState(() => _published = value);
                },
                onSave: () => _saveProfile(),
              ),
              const SizedBox(height: 16),
              _AddTextBlockCard(
                titleController: _newTitleController,
                bodyController: _newBodyController,
                saving: _saving,
                onAdd: () => _createTextBlock(),
              ),
              const SizedBox(height: 16),
              _AddMediaBlockCard(
                titleController: _mediaTitleController,
                captionController: _mediaCaptionController,
                selectedType: _selectedMediaType,
                saving: _saving,
                uploadProgress: _uploadProgress,
                onTypeChanged: (value) {
                  if (value == null) return;
                  setState(() => _selectedMediaType = value);
                },
                onAdd: () => _createMediaBlock(),
              ),
              const SizedBox(height: 16),
              _BlocksCard(
                blocks: profile.blocks,
                saving: _saving,
                onEdit: _editBlock,
                onDelete: _deleteBlock,
              ),
            ],
          ),
        );
      },
    );
  }

  void _syncForm(TeacherIdentityEditorProfile profile) {
    if (_loadedTeacherId == profile.teacherId) return;
    _loadedTeacherId = profile.teacherId;
    _shortBioController.text = profile.shortBio;
    _published = profile.published;
  }

  Future<void> _saveProfile() async {
    setState(() => _saving = true);
    try {
      final repository = ref.read(teacherIdentityRepositoryProvider);
      await repository.updateEditorIdentity(
        shortBio: _shortBioController.text,
        published: _published,
      );
      ref.invalidate(teacherIdentityEditorProvider);
      _showSnack('Lärarprofilen är sparad.');
    } catch (_) {
      _showSnack('Lärarprofilen kunde inte sparas.');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _createTextBlock() async {
    final body = _newBodyController.text.trim();
    if (body.isEmpty) {
      _showSnack('Textblocket behöver innehåll.');
      return;
    }
    setState(() => _saving = true);
    try {
      final repository = ref.read(teacherIdentityRepositoryProvider);
      await repository.createTextBlock(
        title: _newTitleController.text,
        body: body,
      );
      _newTitleController.clear();
      _newBodyController.clear();
      ref.invalidate(teacherIdentityEditorProvider);
      _showSnack('Textblocket är tillagt.');
    } catch (_) {
      _showSnack('Textblocket kunde inte läggas till.');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _createMediaBlock() async {
    final picked = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: _allowedExtensionsFor(_selectedMediaType),
      allowMultiple: false,
      withData: true,
    );
    if (!mounted || picked == null || picked.files.isEmpty) return;
    final file = picked.files.single;
    final bytes = file.bytes;
    if (bytes == null || bytes.isEmpty) {
      _showSnack('Filen kunde inte läsas.');
      return;
    }
    final mimeType = _mimeTypeFor(file.name, bytes);
    setState(() {
      _saving = true;
      _uploadProgress = 0;
    });
    try {
      final repository = ref.read(teacherIdentityRepositoryProvider);
      await repository.createMediaBlock(
        type: _selectedMediaType,
        title: _mediaTitleController.text,
        caption: _mediaCaptionController.text,
        data: bytes,
        filename: file.name,
        mimeType: mimeType,
        onProgress: (sent, total) {
          if (!mounted) return;
          final resolvedTotal = total > 0 ? total : bytes.length;
          setState(() {
            _uploadProgress = (sent / resolvedTotal).clamp(0.0, 1.0);
          });
        },
      );
      _mediaTitleController.clear();
      _mediaCaptionController.clear();
      ref.invalidate(teacherIdentityEditorProvider);
      _showSnack('Mediablocket är tillagt.');
    } catch (_) {
      _showSnack('Mediablocket kunde inte laddas upp.');
    } finally {
      if (mounted) {
        setState(() {
          _saving = false;
          _uploadProgress = null;
        });
      }
    }
  }

  Future<void> _editBlock(TeacherIdentityEditorBlock block) async {
    if (block.type != 'text') {
      _showSnack('Det här blocket hanteras via mediaflödet.');
      return;
    }
    final result = await showDialog<_TextBlockDraft>(
      context: context,
      builder: (context) => _TextBlockDialog(block: block),
    );
    if (result == null || result.body.trim().isEmpty) return;
    setState(() => _saving = true);
    try {
      final repository = ref.read(teacherIdentityRepositoryProvider);
      await repository.updateTextBlock(
        blockId: block.id,
        title: result.title,
        body: result.body,
      );
      ref.invalidate(teacherIdentityEditorProvider);
      _showSnack('Textblocket är sparat.');
    } catch (_) {
      _showSnack('Textblocket kunde inte sparas.');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _deleteBlock(TeacherIdentityEditorBlock block) async {
    setState(() => _saving = true);
    try {
      final repository = ref.read(teacherIdentityRepositoryProvider);
      await repository.deleteBlock(block.id);
      ref.invalidate(teacherIdentityEditorProvider);
      _showSnack('Blocket är borttaget.');
    } catch (_) {
      _showSnack('Blocket kunde inte tas bort.');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  void _showSnack(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(message)));
  }
}

class _ProfileSettingsCard extends StatelessWidget {
  const _ProfileSettingsCard({
    required this.shortBioController,
    required this.published,
    required this.saving,
    required this.onPublishedChanged,
    required this.onSave,
  });

  final TextEditingController shortBioController;
  final bool published;
  final bool saving;
  final ValueChanged<bool> onPublishedChanged;
  final VoidCallback onSave;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(20),
      opacity: 0.18,
      borderRadius: BorderRadius.circular(24),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Publicerad läraridentitet',
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          const SizedBox(height: 14),
          TextField(
            controller: shortBioController,
            maxLines: 4,
            maxLength: 1000,
            decoration: const InputDecoration(
              labelText: 'Kort bio',
              border: OutlineInputBorder(),
            ),
          ),
          SwitchListTile(
            value: published,
            onChanged: saving ? null : onPublishedChanged,
            contentPadding: EdgeInsets.zero,
            title: const Text('Publicera lärarprofil'),
          ),
          const SizedBox(height: 10),
          Align(
            alignment: Alignment.centerRight,
            child: GradientButton(
              onPressed: saving ? null : onSave,
              gradient: kBrandBluePurpleGradient,
              borderRadius: BorderRadius.circular(12),
              child: Text(saving ? 'Sparar...' : 'Spara'),
            ),
          ),
        ],
      ),
    );
  }
}

class _AddTextBlockCard extends StatelessWidget {
  const _AddTextBlockCard({
    required this.titleController,
    required this.bodyController,
    required this.saving,
    required this.onAdd,
  });

  final TextEditingController titleController;
  final TextEditingController bodyController;
  final bool saving;
  final VoidCallback onAdd;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(20),
      opacity: 0.16,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Nytt textblock',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: titleController,
            decoration: const InputDecoration(
              labelText: 'Rubrik',
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: bodyController,
            minLines: 4,
            maxLines: 8,
            decoration: const InputDecoration(
              labelText: 'Text',
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerRight,
            child: OutlinedButton.icon(
              onPressed: saving ? null : onAdd,
              icon: const Icon(Icons.add_rounded),
              label: const Text('Lägg till'),
            ),
          ),
        ],
      ),
    );
  }
}

class _AddMediaBlockCard extends StatelessWidget {
  const _AddMediaBlockCard({
    required this.titleController,
    required this.captionController,
    required this.selectedType,
    required this.saving,
    required this.uploadProgress,
    required this.onTypeChanged,
    required this.onAdd,
  });

  final TextEditingController titleController;
  final TextEditingController captionController;
  final String selectedType;
  final bool saving;
  final double? uploadProgress;
  final ValueChanged<String?> onTypeChanged;
  final VoidCallback onAdd;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(20),
      opacity: 0.16,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Nytt mediablock',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: selectedType,
            decoration: const InputDecoration(
              labelText: 'Typ',
              border: OutlineInputBorder(),
            ),
            items: const [
              DropdownMenuItem(value: 'image', child: Text('Bild')),
              DropdownMenuItem(value: 'video', child: Text('Video')),
              DropdownMenuItem(value: 'audio', child: Text('Ljud')),
              DropdownMenuItem(value: 'pdf', child: Text('PDF')),
            ],
            onChanged: saving ? null : onTypeChanged,
          ),
          const SizedBox(height: 10),
          TextField(
            controller: titleController,
            enabled: !saving,
            decoration: const InputDecoration(
              labelText: 'Rubrik',
              border: OutlineInputBorder(),
            ),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: captionController,
            enabled: !saving,
            minLines: 2,
            maxLines: 4,
            decoration: const InputDecoration(
              labelText: 'Bildtext eller beskrivning',
              border: OutlineInputBorder(),
            ),
          ),
          if (uploadProgress != null) ...[
            const SizedBox(height: 12),
            LinearProgressIndicator(value: uploadProgress),
          ],
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.centerRight,
            child: OutlinedButton.icon(
              onPressed: saving ? null : onAdd,
              icon: const Icon(Icons.upload_file_rounded),
              label: const Text('Välj fil'),
            ),
          ),
        ],
      ),
    );
  }
}

class _BlocksCard extends StatelessWidget {
  const _BlocksCard({
    required this.blocks,
    required this.saving,
    required this.onEdit,
    required this.onDelete,
  });

  final List<TeacherIdentityEditorBlock> blocks;
  final bool saving;
  final ValueChanged<TeacherIdentityEditorBlock> onEdit;
  final ValueChanged<TeacherIdentityEditorBlock> onDelete;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(20),
      opacity: 0.16,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Block',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          const SizedBox(height: 10),
          if (blocks.isEmpty)
            const Text('Inga block ännu.')
          else
            for (final block in blocks)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: CircleAvatar(child: Text('${block.position}')),
                title: Text(
                  block.title?.trim().isNotEmpty == true
                      ? block.title!
                      : block.type,
                ),
                subtitle: Text(
                  block.type == 'text'
                      ? block.body ?? ''
                      : 'Media: ${block.mediaState ?? 'väntar'}',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                trailing: Wrap(
                  spacing: 4,
                  children: [
                    IconButton(
                      onPressed: saving ? null : () => onEdit(block),
                      icon: const Icon(Icons.edit_rounded),
                      tooltip: 'Redigera',
                    ),
                    IconButton(
                      onPressed: saving ? null : () => onDelete(block),
                      icon: const Icon(Icons.delete_outline_rounded),
                      tooltip: 'Ta bort',
                    ),
                  ],
                ),
              ),
        ],
      ),
    );
  }
}

class _TextBlockDraft {
  const _TextBlockDraft({required this.title, required this.body});

  final String title;
  final String body;
}

class _TextBlockDialog extends StatefulWidget {
  const _TextBlockDialog({required this.block});

  final TeacherIdentityEditorBlock block;

  @override
  State<_TextBlockDialog> createState() => _TextBlockDialogState();
}

class _TextBlockDialogState extends State<_TextBlockDialog> {
  late final TextEditingController _titleController;
  late final TextEditingController _bodyController;

  @override
  void initState() {
    super.initState();
    _titleController = TextEditingController(text: widget.block.title ?? '');
    _bodyController = TextEditingController(text: widget.block.body ?? '');
  }

  @override
  void dispose() {
    _titleController.dispose();
    _bodyController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Redigera textblock'),
      content: SizedBox(
        width: 520,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: _titleController,
              decoration: const InputDecoration(labelText: 'Rubrik'),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _bodyController,
              minLines: 5,
              maxLines: 10,
              decoration: const InputDecoration(labelText: 'Text'),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('Avbryt'),
        ),
        FilledButton(
          onPressed: () => Navigator.of(context).pop(
            _TextBlockDraft(
              title: _titleController.text,
              body: _bodyController.text,
            ),
          ),
          child: const Text('Spara'),
        ),
      ],
    );
  }
}

List<String> _allowedExtensionsFor(String type) {
  return switch (type) {
    'image' => const ['jpg', 'jpeg', 'png', 'webp'],
    'video' => const ['mp4', 'mov', 'webm'],
    'audio' => const ['mp3', 'wav', 'm4a'],
    'pdf' => const ['pdf'],
    _ => const ['jpg', 'jpeg', 'png', 'webp'],
  };
}

String _mimeTypeFor(String filename, Uint8List bytes) {
  final sniffed = lookupMimeType(filename, headerBytes: bytes);
  if (sniffed != null && sniffed.trim().isNotEmpty) {
    return sniffed;
  }
  final lower = filename.toLowerCase();
  if (lower.endsWith('.m4a')) return 'audio/mp4';
  if (lower.endsWith('.mp3')) return 'audio/mpeg';
  if (lower.endsWith('.wav')) return 'audio/wav';
  if (lower.endsWith('.mov')) return 'video/quicktime';
  if (lower.endsWith('.webm')) return 'video/webm';
  if (lower.endsWith('.mp4')) return 'video/mp4';
  if (lower.endsWith('.pdf')) return 'application/pdf';
  return 'application/octet-stream';
}
