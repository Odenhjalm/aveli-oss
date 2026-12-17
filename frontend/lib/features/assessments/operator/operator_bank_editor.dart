import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'operator_assessment_models.dart';
import 'operator_assessment_providers.dart';
import 'operator_assessment_repository.dart';

bool _invalidOptions(OperatorBankQuestion question) =>
    question.options.length < 4 ||
    question.options.any(operatorBankTextIsBlank);

bool _invalidKey(OperatorBankQuestion question) =>
    question.correct.isEmpty ||
    (question.kind == 'single' && question.correct.length != 1) ||
    question.correct.any(
      (index) => index < 0 || index >= question.options.length,
    );

class OperatorBankSection extends ConsumerWidget {
  const OperatorBankSection({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final bank = ref.watch(operatorAssessmentBankProvider);
    final text = ref.watch(assessmentPresentationTextsProvider).asData?.value;
    return bank.when(
      skipLoadingOnRefresh: false,
      data: (value) => OperatorBankEditor(key: ValueKey(value), bank: value),
      loading: () => AssessmentAsyncView(
        text: text,
        textId: '${operatorPrefix}loading',
        loading: true,
      ),
      error: (error, stack) => AssessmentAsyncView(
        text: text,
        textId: '${operatorPrefix}load_failed',
        retryTextId: '${operatorPrefix}retry',
        onRetry: () {
          ref.invalidate(operatorAssessmentBankProvider);
          ref.invalidate(assessmentPresentationTextsProvider);
        },
      ),
    );
  }
}

class OperatorBankEditor extends ConsumerStatefulWidget {
  const OperatorBankEditor({super.key, required this.bank});
  final OperatorBank bank;
  @override
  ConsumerState<OperatorBankEditor> createState() => _OperatorBankEditorState();
}

class _OperatorBankEditorState extends ConsumerState<OperatorBankEditor> {
  late OperatorBank _bank;
  late List<OperatorBankQuestion> _questions;
  bool _dirty = false, _busy = false, _needsRefresh = false;
  String? _message;
  int _generation = 0;
  @override
  void initState() {
    super.initState();
    _replace(widget.bank);
  }

  void _replace(OperatorBank bank) {
    _bank = bank;
    _questions = bank.questions
        .map(
          (q) => OperatorBankQuestion(
            id: q.id,
            position: q.position,
            kind: q.kind,
            prompt: q.prompt,
            options: List.of(q.options),
            explanation: q.explanation,
            correct: Set.of(q.correct),
          ),
        )
        .toList();
    _dirty = false;
    _needsRefresh = false;
    _generation++;
  }

  void _changed(VoidCallback action) {
    setState(() {
      action();
      _dirty = true;
    });
  }

  bool get _hasLocalErrors => _questions.any(
    (question) => _invalidOptions(question) || _invalidKey(question),
  );

  Future<void> _save() async {
    if (_hasLocalErrors) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final saved = await ref
          .read(operatorAssessmentRepositoryProvider)
          .saveBank(_questions);
      if (mounted) {
        setState(() {
          _replace(saved);
          _message = saved.presentation.text('status');
        });
      }
    } catch (error) {
      _failed(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _failed(Object error) {
    if (mounted) {
      setState(() {
        _message = error is OperatorCommandRefused
            ? error.refusal.message
            : _bank.text.text('${operatorPrefix}command_failed');
        _needsRefresh = true;
      });
    }
  }

  Future<void> _publish() async {
    if (_hasLocalErrors) return;
    final text = _bank.text;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(_bank.presentation.text('publish_title')),
        content: Text(_bank.presentation.text('publish_body')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(text.text('${operatorPrefix}cancel')),
          ),
          FilledButton(
            style: assessmentFilledButtonStyle(),
            onPressed: () => Navigator.pop(context, true),
            child: Text(text.text('${operatorPrefix}bank.publish.cta')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final repo = ref.read(operatorAssessmentRepositoryProvider);
      final status = await repo.publishBank();
      final next = await repo.bank();
      if (mounted) {
        setState(() {
          _replace(next);
          _message = status;
        });
      }
    } catch (error) {
      _failed(error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final text = _bank.text;
    final enabled = !_busy && !_needsRefresh;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          text.text('${operatorPrefix}bank.title'),
          style: Theme.of(context).textTheme.headlineSmall,
        ),
        Text(text.text('${operatorPrefix}bank.body')),
        Text(_bank.presentation.text('status')),
        if (_questions.isEmpty) Text(text.text('${operatorPrefix}bank.empty')),
        for (final q in _questions)
          Card(
            key: ValueKey('bank-$_generation-${q.position}'),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('${q.position}'),
                  TextFormField(
                    key: ValueKey('bank-prompt-${q.position}'),
                    initialValue: q.prompt,
                    enabled: enabled,
                    maxLines: null,
                    decoration: InputDecoration(
                      labelText: text.text(
                        '${operatorPrefix}bank.question.label',
                      ),
                    ),
                    onChanged: (value) => _changed(() => q.prompt = value),
                  ),
                  DropdownButtonFormField<String>(
                    key: ValueKey('bank-kind-${q.position}'),
                    initialValue: q.kind,
                    decoration: InputDecoration(
                      labelText: text.text('${operatorPrefix}bank.kind.label'),
                    ),
                    items: [
                      for (final kind in ['single', 'multi'])
                        DropdownMenuItem(
                          value: kind,
                          child: Text(
                            text.text('${operatorPrefix}bank.kind.$kind'),
                          ),
                        ),
                    ],
                    onChanged: enabled
                        ? (value) {
                            if (value != null) {
                              _changed(() => q.kind = value);
                            }
                          }
                        : null,
                  ),
                  Text(text.text('${operatorPrefix}bank.${q.kind}.help')),
                  if (_invalidKey(q))
                    Text(
                      text.text('${operatorPrefix}bank.invalid_key'),
                      key: ValueKey('bank-key-error-${q.position}'),
                    ),
                  if (_invalidOptions(q))
                    Text(
                      text.text('${operatorPrefix}bank.invalid_options'),
                      key: ValueKey('bank-options-error-${q.position}'),
                    ),
                  for (var i = 0; i < q.options.length; i++)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Column(
                        children: [
                          TextFormField(
                            key: ValueKey('bank-option-${q.position}-$i'),
                            initialValue: q.options[i],
                            enabled: enabled,
                            decoration: InputDecoration(
                              labelText: text.text(
                                '${operatorPrefix}bank.option.label',
                              ),
                            ),
                            onChanged: (value) =>
                                _changed(() => q.options[i] = value),
                          ),
                          CheckboxListTile(
                            key: ValueKey('bank-correct-${q.position}-$i'),
                            contentPadding: EdgeInsets.zero,
                            value: q.correct.contains(i),
                            title: Text(
                              text.text('${operatorPrefix}bank.correct.option'),
                            ),
                            onChanged: enabled
                                ? (checked) => _changed(() {
                                    if (checked == true) {
                                      if (q.kind == 'single') q.correct.clear();
                                      q.correct.add(i);
                                    } else {
                                      q.correct.remove(i);
                                    }
                                  })
                                : null,
                          ),
                        ],
                      ),
                    ),
                  TextFormField(
                    key: ValueKey('bank-explanation-${q.position}'),
                    initialValue: q.explanation,
                    enabled: enabled,
                    maxLines: null,
                    decoration: InputDecoration(
                      labelText: text.text(
                        '${operatorPrefix}bank.explanation.label',
                      ),
                    ),
                    onChanged: (value) => _changed(() => q.explanation = value),
                  ),
                ],
              ),
            ),
          ),
        if (_message case final message?)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Text(message),
          ),
        Wrap(
          spacing: 12,
          runSpacing: 8,
          children: [
            OutlinedButton(
              onPressed: enabled
                  ? () => _changed(() {
                      _questions.add(
                        OperatorBankQuestion(
                          position:
                              _questions.fold<int>(
                                0,
                                (largest, q) =>
                                    q.position > largest ? q.position : largest,
                              ) +
                              1,
                        ),
                      );
                    })
                  : null,
              child: Text(text.text('${operatorPrefix}bank.add')),
            ),
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey('bank-save'),
              onPressed: enabled && _dirty && !_hasLocalErrors ? _save : null,
              child: Text(text.text('${operatorPrefix}bank.save')),
            ),
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey('bank-publish'),
              onPressed:
                  enabled &&
                      !_dirty &&
                      _questions.isNotEmpty &&
                      !_hasLocalErrors
                  ? _publish
                  : null,
              child: Text(text.text('${operatorPrefix}bank.publish.cta')),
            ),
            OutlinedButton(
              onPressed: _busy
                  ? null
                  : () => ref.invalidate(operatorAssessmentBankProvider),
              child: Text(text.text('${operatorPrefix}refresh')),
            ),
          ],
        ),
      ],
    );
  }
}
