import 'package:flutter/material.dart';

const int kPackageDescriptionMinLength = 80;
const int kPackageDescriptionMaxLength = 4000;

typedef PackageDescriptionErrorMessage =
    String Function(Object error, {required bool saving});

Future<bool> showSpecialOfferPackageDescriptionEditor(
  BuildContext context, {
  required String initialText,
  required Future<void> Function(String) onSave,
  required Future<String> Function(String)? onSuggest,
  required PackageDescriptionErrorMessage errorMessage,
}) async {
  final saved = await showDialog<bool>(
    context: context,
    barrierDismissible: false,
    builder: (_) => _PackageDescriptionEditorDialog(
      initialText: initialText,
      onSave: onSave,
      onSuggest: onSuggest,
      errorMessage: errorMessage,
    ),
  );
  return saved == true;
}

class _PackageDescriptionEditorDialog extends StatefulWidget {
  const _PackageDescriptionEditorDialog({
    required this.initialText,
    required this.onSave,
    required this.onSuggest,
    required this.errorMessage,
  });

  final String initialText;
  final Future<void> Function(String) onSave;
  final Future<String> Function(String)? onSuggest;
  final PackageDescriptionErrorMessage errorMessage;

  @override
  State<_PackageDescriptionEditorDialog> createState() =>
      _PackageDescriptionEditorDialogState();
}

enum _Action { save, suggest }

class _PackageDescriptionEditorDialogState
    extends State<_PackageDescriptionEditorDialog> {
  late final _text = TextEditingController(text: widget.initialText);
  final _guidance = TextEditingController();
  _Action? _action;
  String? _suggestion;
  String? _error;

  @override
  void dispose() {
    _text.dispose();
    _guidance.dispose();
    super.dispose();
  }

  Future<void> _submit(_Action action) async {
    if (_action != null) return;
    setState(() {
      _action = action;
      _error = null;
    });
    try {
      if (action == _Action.save) {
        await widget.onSave(_text.text.trim());
        if (mounted) Navigator.of(context).pop(true);
      } else {
        final suggestion = await widget.onSuggest!(_guidance.text);
        if (mounted) setState(() => _suggestion = suggestion);
      }
    } catch (error) {
      if (mounted) {
        setState(
          () => _error = widget.errorMessage(
            error,
            saving: action == _Action.save,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _action = null);
    }
  }

  void _useSuggestion(String suggestion) {
    setState(() {
      _text.value = TextEditingValue(
        text: suggestion,
        selection: TextSelection.collapsed(offset: suggestion.length),
      );
      _suggestion = null;
      _error = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    final trimmed = _text.text.trim();
    final tooShort = trimmed.length < kPackageDescriptionMinLength;
    final canSave =
        _action == null && !tooShort && trimmed != widget.initialText.trim();
    final suggestion = _suggestion;
    return PopScope(
      canPop: _action == null,
      child: AlertDialog(
        scrollable: true,
        title: const Text('Paketbeskrivning'),
        content: SizedBox(
          width: 520,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TextField(
                key: const ValueKey('special-offer-package-description-editor'),
                controller: _text,
                autofocus: true,
                readOnly: _action == _Action.save,
                minLines: 4,
                maxLines: 8,
                maxLength: kPackageDescriptionMaxLength,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'Din beskrivning',
                  alignLabelWithHint: true,
                ),
              ),
              if (tooShort)
                Text(
                  'Skriv minst $kPackageDescriptionMinLength tecken.',
                  key: const ValueKey(
                    'special-offer-package-description-too-short',
                  ),
                ),
              if (widget.onSuggest != null)
                ExpansionTile(
                  title: const Text('Skrivhjälp (valfritt)'),
                  tilePadding: EdgeInsets.zero,
                  children: [
                    TextField(
                      key: const ValueKey(
                        'special-offer-package-description-guidance-field',
                      ),
                      controller: _guidance,
                      maxLength: 500,
                      decoration: const InputDecoration(
                        labelText: 'Önskemål för förslaget (valfritt)',
                      ),
                    ),
                    TextButton.icon(
                      onPressed: _action == null
                          ? () => _submit(_Action.suggest)
                          : null,
                      icon: const Icon(Icons.auto_awesome_outlined),
                      label: Text(
                        _action == _Action.suggest
                            ? 'Hämtar förslag…'
                            : 'Föreslå text',
                      ),
                    ),
                    if (suggestion != null) ...[
                      SelectableText(suggestion),
                      TextButton(
                        onPressed: _action == null
                            ? () => _useSuggestion(suggestion)
                            : null,
                        child: const Text('Använd förslaget i min text'),
                      ),
                    ],
                  ],
                ),
              if (_error != null)
                Semantics(
                  liveRegion: true,
                  child: Text(
                    _error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: _action == null
                ? () => Navigator.of(context).pop(false)
                : null,
            child: const Text('Avbryt'),
          ),
          FilledButton(
            key: const ValueKey('special-offer-package-description-save'),
            onPressed: canSave ? () => _submit(_Action.save) : null,
            child: Text(
              _action == _Action.save ? 'Sparar…' : 'Spara beskrivningen',
            ),
          ),
        ],
      ),
    );
  }
}
