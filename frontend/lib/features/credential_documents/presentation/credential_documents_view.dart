import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'package:aveli/features/credential_documents/data/document_projection.dart';

typedef DocumentActionHandler =
    Future<void> Function(
      DocumentAction action, {
      String? studentName,
      String? reasonCode,
    });
typedef DocumentViewerBuilder =
    Widget Function(BuildContext context, CredentialDocument document);

class CredentialDocumentsList extends StatelessWidget {
  const CredentialDocumentsList({
    super.key,
    required this.title,
    required this.emptyMessage,
    required this.items,
    required this.onOpen,
    this.coverBuilder,
  });
  final String title;
  final String emptyMessage;
  final List<DocumentProjection> items;
  final ValueChanged<DocumentProjection> onOpen;
  final Widget Function(BuildContext, DocumentProjection)? coverBuilder;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        title,
        style: Theme.of(
          context,
        ).textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.w700),
      ),
      const SizedBox(height: 24),
      if (items.isEmpty) Text(emptyMessage),
      LayoutBuilder(
        builder: (context, constraints) {
          final columns = constraints.maxWidth >= 900
              ? 3
              : constraints.maxWidth >= 600
              ? 2
              : 1;
          final width = (constraints.maxWidth - (columns - 1) * 18) / columns;
          return Wrap(
            spacing: 18,
            runSpacing: 18,
            children: [
              for (final item in items)
                SizedBox(
                  width: width,
                  child: Card(
                    clipBehavior: Clip.antiAlias,
                    child: InkWell(
                      key: ValueKey(
                        'document-card-${item.credential.credentialId}',
                      ),
                      onTap: () => onOpen(item),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          if (coverBuilder != null && item.canDisplayDocument)
                            SizedBox(
                              height: 220,
                              width: double.infinity,
                              child: coverBuilder!(context, item),
                            ),
                          Padding(
                            padding: const EdgeInsets.all(22),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  item.credential.title,
                                  style: Theme.of(context).textTheme.titleLarge
                                      ?.copyWith(fontWeight: FontWeight.w700),
                                ),
                                const SizedBox(height: 12),
                                if (item.credential.status == 'revoked')
                                  Text(
                                    item.credential.presentation.text('record'),
                                    style: Theme.of(
                                      context,
                                    ).textTheme.bodyMedium,
                                  )
                                else ...[
                                  Text(
                                    item.credential.presentation.text(
                                      'issued_by',
                                    ),
                                    style: Theme.of(
                                      context,
                                    ).textTheme.bodyMedium,
                                  ),
                                  const SizedBox(height: 6),
                                  Text(
                                    item.credential.presentation.text(
                                      'examiner',
                                    ),
                                    style: Theme.of(
                                      context,
                                    ).textTheme.bodyMedium,
                                  ),
                                ],
                                if (item.presentation.optional('status')
                                    case final String status) ...[
                                  const SizedBox(height: 12),
                                  Text(status),
                                ],
                                const SizedBox(height: 18),
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        item.presentation.text('open_label'),
                                        style: TextStyle(
                                          color: Theme.of(
                                            context,
                                          ).colorScheme.primary,
                                          fontWeight: FontWeight.w700,
                                        ),
                                      ),
                                    ),
                                    const Icon(
                                      Icons.arrow_forward_rounded,
                                      size: 20,
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
            ],
          );
        },
      ),
    ],
  );
}

class CredentialDocumentDetail extends StatefulWidget {
  const CredentialDocumentDetail({
    super.key,
    required this.projection,
    required this.onAction,
    required this.onBack,
    required this.viewerBuilder,
    this.interactionError,
  });
  final DocumentProjection projection;
  final DocumentActionHandler onAction;
  final VoidCallback onBack;
  final DocumentViewerBuilder viewerBuilder;
  final String? interactionError;
  @override
  State<CredentialDocumentDetail> createState() =>
      _CredentialDocumentDetailState();
}

class _CredentialDocumentDetailState extends State<CredentialDocumentDetail> {
  late final TextEditingController _name;
  final _form = GlobalKey<FormState>();
  bool _correcting = false;
  bool _busy = false;
  String _reason = 'name_typo';

  @override
  void initState() {
    super.initState();
    _name = TextEditingController(
      text:
          widget.projection.suggestedName ??
          widget.projection.currentName ??
          '',
    );
  }

  @override
  void didUpdateWidget(CredentialDocumentDetail oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.projection.credential.credentialId !=
            widget.projection.credential.credentialId ||
        oldWidget.projection.status != widget.projection.status ||
        oldWidget.projection.correctionStatus !=
            widget.projection.correctionStatus) {
      _correcting = false;
      _name.text =
          widget.projection.suggestedName ??
          widget.projection.currentName ??
          '';
    }
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _run(DocumentAction action, {bool withName = false}) async {
    if (_busy || (withName && !(_form.currentState?.validate() ?? false))) {
      return;
    }
    setState(() => _busy = true);
    try {
      await widget.onAction(
        action,
        studentName: withName ? _name.text : null,
        reasonCode: _correcting ? _reason : null,
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _button(
    DocumentAction a, {
    bool primary = false,
    bool withName = false,
  }) {
    return primary
        ? FilledButton(
            key: ValueKey('document-action-${a.id}'),
            onPressed: _busy ? null : () => _run(a, withName: withName),
            child: Text(a.label),
          )
        : OutlinedButton(
            key: ValueKey('document-action-${a.id}'),
            onPressed: _busy ? null : () => _run(a, withName: withName),
            child: Text(a.label),
          );
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.projection;
    final t = Theme.of(context).textTheme;
    final nameAction = p.action('confirm_name');
    final correctionAction = p.action('request_correction');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: const ValueKey('document-back'),
            onPressed: _busy ? null : widget.onBack,
            icon: const Icon(Icons.arrow_back_rounded, size: 20),
            label: Text(p.presentation.text('back_label')),
          ),
        ),
        const SizedBox(height: 18),
        Text(
          p.credential.title,
          style: t.headlineLarge?.copyWith(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 12),
        if (p.credential.status == 'revoked') ...[
          Text(p.credential.presentation.text('body'), style: t.bodyLarge),
          const SizedBox(height: 6),
          Text(p.credential.presentation.text('record'), style: t.bodyMedium),
        ] else ...[
          Text(p.credential.presentation.text('issued_by'), style: t.bodyLarge),
          const SizedBox(height: 6),
          Text(p.credential.presentation.text('number'), style: t.bodyMedium),
          const SizedBox(height: 6),
          Text(p.credential.presentation.text('examiner'), style: t.bodyMedium),
        ],
        const SizedBox(height: 24),
        if (p.presentation.optional('status') case final String status)
          _Notice(
            key: const ValueKey('document-status'),
            text: status,
            icon: p.status == 'revoked' ? Icons.block : Icons.info_outline,
          ),
        if (p.presentation.optional('correction') case final String correction)
          _Notice(
            key: const ValueKey('document-correction-status'),
            text: correction,
            icon: Icons.edit_note_rounded,
          ),
        if (widget.interactionError case final String error)
          _Notice(
            key: const ValueKey('document-error'),
            text: error,
            icon: Icons.error_outline,
          ),
        if (nameAction != null || (_correcting && correctionAction != null))
          Card(
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Form(
                key: _form,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      p.presentation.text('name_prompt'),
                      style: t.titleMedium,
                    ),
                    const SizedBox(height: 16),
                    TextFormField(
                      key: const ValueKey('document-name-input'),
                      controller: _name,
                      enabled: !_busy,
                      maxLength: 120,
                      maxLengthEnforcement: MaxLengthEnforcement.none,
                      textCapitalization: TextCapitalization.words,
                      autofillHints: const [AutofillHints.name],
                      decoration: InputDecoration(
                        labelText: p.presentation.text(
                          _correcting ? 'correction_name_label' : 'name_label',
                        ),
                      ),
                      validator: (v) =>
                          v == null ||
                              v.trim().isEmpty ||
                              v.trim().runes.length > 120
                          ? p.presentation.text('name_error')
                          : null,
                    ),
                    if (_correcting)
                      Padding(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        child: DropdownButtonFormField<String>(
                          initialValue: _reason,
                          items: [
                            DropdownMenuItem(
                              value: 'name_typo',
                              child: Text(
                                p.presentation.text('reason_typo_label'),
                              ),
                            ),
                            DropdownMenuItem(
                              value: 'name_change',
                              child: Text(
                                p.presentation.text('reason_change_label'),
                              ),
                            ),
                          ],
                          onChanged: _busy
                              ? null
                              : (v) {
                                  if (v != null) setState(() => _reason = v);
                                },
                        ),
                      ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 12,
                      runSpacing: 12,
                      children: [
                        _button(
                          _correcting
                              ? DocumentAction(
                                  id: correctionAction!.id,
                                  label: p.presentation.text(
                                    'correction_submit_label',
                                  ),
                                  target: correctionAction.target,
                                )
                              : nameAction!,
                          primary: true,
                          withName: true,
                        ),
                        TextButton(
                          key: const ValueKey('document-cancel'),
                          onPressed: _busy
                              ? null
                              : () {
                                  if (_correcting) {
                                    setState(() {
                                      _correcting = false;
                                      _name.text = p.currentName ?? '';
                                    });
                                  } else {
                                    widget.onBack();
                                  }
                                },
                          child: Text(p.presentation.text('back_label')),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        if (p.canDisplayDocument && !_correcting) ...[
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              if (p.action('save_pdf') case final DocumentAction action)
                _button(action, primary: true),
              if (correctionAction != null)
                OutlinedButton.icon(
                  key: const ValueKey('document-action-request_correction'),
                  onPressed: _busy
                      ? null
                      : () => setState(() {
                          _correcting = true;
                          _name.text = p.currentName ?? '';
                        }),
                  icon: const Icon(Icons.edit_outlined, size: 18),
                  label: Text(correctionAction.label),
                ),
            ],
          ),
          const SizedBox(height: 24),
          widget.viewerBuilder(context, p.document!),
        ],
        if (!_correcting)
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final id in ['refresh', 'retry', 'open_current'])
                if (p.action(id) case final DocumentAction a)
                  _button(a, primary: true),
            ],
          ),
        if (_busy)
          const Padding(
            padding: EdgeInsets.only(top: 16),
            child: LinearProgressIndicator(),
          ),
      ],
    );
  }
}

class _Notice extends StatelessWidget {
  const _Notice({super.key, required this.text, required this.icon});
  final String text;
  final IconData icon;
  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 18),
    padding: const EdgeInsets.all(18),
    decoration: BoxDecoration(
      color: Theme.of(
        context,
      ).colorScheme.secondaryContainer.withValues(alpha: .5),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 22),
        const SizedBox(width: 12),
        Expanded(child: Text(text)),
      ],
    ),
  );
}
