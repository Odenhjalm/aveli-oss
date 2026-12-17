import 'dart:async';

import 'package:flutter/foundation.dart' show listEquals, mapEquals;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/features/assessments/data/assessment_models.dart'
    show AssessmentQuestionKind, SurfaceTextBundle;
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';

class StudioDraftBankReview extends ConsumerStatefulWidget {
  const StudioDraftBankReview({
    super.key,
    required this.assessmentId,
    required this.isFamily,
    required this.bank,
    required this.text,
    required this.busy,
    required this.onChanged,
    required this.onWriteState,
    this.courseId,
    this.isEditorContextCurrent,
  });

  final String assessmentId;
  final String? courseId;
  final bool Function()? isEditorContextCurrent;
  final bool isFamily;
  final StudioDraftBankPayload bank;
  final SurfaceTextBundle text;
  final bool busy;
  final VoidCallback onChanged;
  final ValueChanged<bool> onWriteState;

  @override
  ConsumerState<StudioDraftBankReview> createState() =>
      _StudioDraftBankReviewState();
}

class _StudioDraftBankReviewState extends ConsumerState<StudioDraftBankReview> {
  String get assessmentId => widget.assessmentId;
  bool get isFamily => widget.isFamily;
  StudioDraftBankPayload get bank => widget.bank;
  SurfaceTextBundle get text => widget.text;
  VoidCallback get onChanged => widget.onChanged;
  bool _writing = false, _uncertain = false;
  Set<String> _duplicateQuestionIds = const {};
  String? _duplicateMessage;
  int _epoch = 0;
  final _editorKey = GlobalKey<_QuestionEditDialogState>();
  StudioDraftQuestion? _savedQuestion;

  Iterable<StudioDraftQuestion> get _questions sync* {
    final saved = _savedQuestion;
    for (final question in bank.questions) {
      yield question.id == saved?.id ? saved! : question;
    }
    if (saved != null && !bank.questions.any((q) => q.id == saved.id)) {
      yield saved;
    }
  }

  bool _current(int epoch) => mounted && _epoch == epoch;

  void _invalidateEditor() {
    _epoch += 1;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _editorKey.currentState?.checkContext();
    });
    _writing = false;
    _uncertain = false;
    _duplicateQuestionIds = const {};
    _duplicateMessage = null;
    _savedQuestion = null;
  }

  @override
  void didUpdateWidget(StudioDraftBankReview oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.bank, bank)) {
      _savedQuestion = null;
      _duplicateQuestionIds = const {};
      _duplicateMessage = null;
    }
    if (oldWidget.assessmentId != assessmentId ||
        oldWidget.courseId != widget.courseId ||
        oldWidget.bank.version.id != bank.version.id ||
        (oldWidget.bank.review?.editable != false &&
            bank.review?.editable == false)) {
      _invalidateEditor();
      final epoch = _epoch;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_current(epoch)) widget.onWriteState(false);
      });
    }
  }

  @override
  void dispose() {
    _invalidateEditor();
    final release = widget.onWriteState;
    WidgetsBinding.instance.addPostFrameCallback((_) => release(false));
    super.dispose();
  }

  bool get busy =>
      widget.busy || _writing || _uncertain || bank.review?.editable == false;

  void _change(VoidCallback change) {
    setState(change);
    widget.onWriteState(_writing || _uncertain);
  }

  Future<StudioDraftBankPayload> _read({bool wholeBank = false}) => ref
      .read(studioAssessmentsRepositoryProvider)
      .fetchDraftQuestions(
        assessmentId,
        courseId: wholeBank ? null : widget.courseId,
      );

  Future<void> _recover() async {
    if (_writing) return;
    final epoch = _epoch;
    _change(() => _writing = true);
    try {
      final current = await _read();
      if (_current(epoch)) {
        if (current.version.id != bank.version.id ||
            current.review?.editable == false) {
          _invalidateEditor();
          widget.onWriteState(false);
          onChanged();
          return;
        }
        _change(() {
          _uncertain = false;
          _writing = false;
        });
        onChanged();
      }
    } catch (error) {
      if (_current(epoch) && mounted) {
        if (error is StudioAssessmentRefusal &&
            error.code == StudioAssessmentRefusalCodes.noDraft) {
          _invalidateEditor();
          widget.onWriteState(false);
          onChanged();
          return;
        }
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(studioCommandFailure(error, text))),
        );
      }
    } finally {
      if (_current(epoch)) {
        _change(() => _writing = false);
      }
    }
  }

  Future<void> _act(
    BuildContext context,
    WidgetRef ref,
    Future<dynamic> Function(StudioAssessmentsRepository repo) act,
  ) async {
    if (busy) return;
    final epoch = _epoch;
    _change(() => _writing = true);
    try {
      final result = await act(ref.read(studioAssessmentsRepositoryProvider));
      if (!_current(epoch)) return;
      final status = result is StudioDraftQuestion
          ? result.presentation.optional('status')
          : result is StudioDraftBankPayload
          ? result.presentation.optional('status')
          : null;
      if (context.mounted && status != null) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(status)));
      }
      if (mounted) {
        _change(() => _writing = false);
        onChanged();
      }
    } catch (error) {
      if (!_current(epoch) || !context.mounted) return;
      _change(() {
        _uncertain = true;
        if (error is StudioAssessmentRefusal &&
            error.code == 'diploma_duplicate_subtest') {
          final ids = error.facts['question_ids'];
          if (ids is List && ids.every((id) => id is String && id.isNotEmpty)) {
            _duplicateQuestionIds = ids.cast<String>().toSet();
            _duplicateMessage = error.message;
          }
        }
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(studioCommandFailure(error, text)),
          action: SnackBarAction(
            label: text.text(StudioAssessmentTextIds.refresh),
            onPressed: () => unawaited(_recover()),
          ),
        ),
      );
    } finally {
      if (_current(epoch)) {
        _change(() => _writing = false);
      }
    }
  }

  Future<void> _reject(
    BuildContext context,
    WidgetRef ref,
    StudioDraftQuestion question,
  ) async {
    if (busy) return;
    final epoch = _epoch;
    final confirmation = text.textOrNull(
      StudioAssessmentTextIds.reviewRejectConfirm,
    );
    if (confirmation != null) {
      final confirmed = await studioConfirm(
        context,
        message: confirmation,
        confirmLabel: text.text(StudioAssessmentTextIds.reviewReject),
        cancelLabel: text.text(StudioAssessmentTextIds.questionCancel),
        keyPrefix: 'assessment-reject-${question.id}',
      );
      if (!confirmed || !_current(epoch) || !context.mounted) return;
    }
    await _act(
      context,
      ref,
      (repo) => repo.rejectDraftQuestion(assessmentId, question.id),
    );
  }

  Future<void> _edit(
    BuildContext context,
    WidgetRef ref,
    StudioDraftQuestion? question,
  ) async {
    if (busy) return;
    final epoch = _epoch;
    final targetAssessment = assessmentId;
    final targetVersion = bank.version.id;
    final creationId = const Uuid().v4();
    final revisions = <String, String>{};
    final repo = ref.read(studioAssessmentsRepositoryProvider);
    final editorText = text;
    final notifyChanged = widget.onChanged;
    final ownerRoute = ModalRoute.of(context);
    final contextCurrent = widget.isEditorContextCurrent;
    final container = ProviderScope.containerOf(context, listen: false);
    final bankProvider = widget.courseId == null
        ? studioDraftBankProvider(targetAssessment)
        : studioCourseDraftBankProvider((
            assessmentId: targetAssessment,
            courseId: widget.courseId!,
          ));
    bool editorCurrent() {
      if (!(ownerRoute?.isActive ?? true) ||
          !(contextCurrent?.call() ?? mounted)) {
        return false;
      }
      if (!container.exists(bankProvider)) return true;
      final current = container.read(bankProvider).valueOrNull;
      return current == null ||
          (current.version.id == targetVersion &&
              current.review?.editable != false);
    }

    Future<StudioDraftQuestionEditorState> readEditorBank() async {
      if (!editorCurrent()) throw const _QuestionEditorTargetChanged();
      final current = await repo.fetchQuestionEditorState(targetAssessment);
      if (!editorCurrent() ||
          current.version.id != targetVersion ||
          !current.editable) {
        throw const _QuestionEditorTargetChanged();
      }
      revisions.clear();
      for (final row in current.questions) {
        if (row.editorRevision case final revision?) {
          revisions[row.id] = revision;
        }
      }
      if (_current(epoch)) {
        setState(() {
          _savedQuestion = current.questions
              .where((saved) => saved.id == (question?.id ?? creationId))
              .firstOrNull;
        });
      }
      return current;
    }

    _change(() => _writing = true);
    String? acknowledgement;
    try {
      final initialQuestions = question == null
          ? (await readEditorBank()).questions
          : bank.questions;
      if (!_current(epoch) || !context.mounted) return;
      final route = DialogRoute<bool>(
        context: context,
        barrierDismissible: false,
        builder: (dialogContext) => _QuestionEditDialog(
          key: _editorKey,
          question: question,
          creationId: creationId,
          text: editorText,
          isContextCurrent: editorCurrent,
          isFamily: isFamily,
          position:
              question?.position ??
              initialQuestions.fold<int>(
                    0,
                    (max, q) => q.position > max ? q.position : max,
                  ) +
                  1,
          onUncertain: () {
            if (_current(epoch)) {
              _change(() => _uncertain = true);
            }
          },
          onResolved: () {
            if (_current(epoch)) {
              _change(() => _uncertain = false);
            }
          },
          onRefresh: readEditorBank,
          onSave: (questionId, edit) async {
            if (!editorCurrent()) throw const _QuestionEditorTargetChanged();
            if (questionId != null) {
              final revision = revisions[questionId];
              if (revision == null) throw const _QuestionEditorTargetChanged();
              final guardedEdit = StudioQuestionEditRequest(
                position: edit.position,
                kind: edit.kind,
                prompt: edit.prompt,
                options: edit.options,
                explanation: edit.explanation,
                sourceBlockRef: edit.sourceBlockRef,
                correct: edit.correct,
                source: edit.source,
                expectedRevision: revision,
              );
              final result = await repo.editDraftQuestion(
                targetAssessment,
                questionId,
                guardedEdit,
                expectedVersionId: targetVersion,
              );
              if (!editorCurrent()) throw const _QuestionEditorTargetChanged();
              if (result.id != questionId ||
                  result.versionId != targetVersion) {
                throw StateError(
                  'Question save acknowledgement does not match its target',
                );
              }
              revisions.remove(result.id);
              if (result.editorRevision case final revision?) {
                revisions[result.id] = revision;
              }
              if (_current(epoch)) setState(() => _savedQuestion = result);
              acknowledgement = result.presentation.optional('status');
            } else {
              final result = await repo.saveDraftQuestions(targetAssessment, [
                StudioDraftQuestionInput(
                  creationId: creationId,
                  position: edit.position!,
                  kind: edit.kind,
                  prompt: edit.prompt,
                  options: edit.options,
                  explanation: edit.explanation,
                  sourceBlockRef: edit.sourceBlockRef,
                  correct: edit.correct,
                ),
              ], expectedVersionId: targetVersion);
              if (!editorCurrent() || result.version.id != targetVersion) {
                throw const _QuestionEditorTargetChanged();
              }
              final savedQuestion = result.questions.single;
              revisions.remove(savedQuestion.id);
              if (savedQuestion.editorRevision case final revision?) {
                revisions[savedQuestion.id] = revision;
              }
              if (_current(epoch)) {
                setState(() => _savedQuestion = savedQuestion);
              }
              acknowledgement = result.presentation.optional('status');
            }
          },
        ),
      );
      final saved = await Navigator.of(
        context,
        rootNavigator: true,
      ).push(route);
      if (saved == true && editorCurrent()) {
        if (_current(epoch)) _change(() => _writing = false);
        if (context.mounted && acknowledgement != null) {
          final message = acknowledgement!;
          ScaffoldMessenger.of(
            context,
          ).showSnackBar(SnackBar(content: Text(message)));
        }
        notifyChanged();
      } else if (editorCurrent() && _uncertain) {
        if (_current(epoch)) {
          _change(() {
            _writing = false;
            _uncertain = false;
          });
        }
        notifyChanged();
      }
    } catch (error) {
      if (_current(epoch) && context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              error is StudioAssessmentRefusal
                  ? error.message
                  : editorText.text(StudioAssessmentTextIds.loadFailed),
            ),
          ),
        );
        if (error is StudioAssessmentRefusal) onChanged();
      }
    } finally {
      if (_current(epoch)) {
        _change(() => _writing = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    if (!text.has('assessment.studio.checklist.answer_key')) {
      return StudioAsyncState(text: text, loading: false, onRetry: onChanged);
    }
    final approvedLabel = text.textOrNull(
      StudioAssessmentTextIds.reviewApproved,
    );
    return Column(
      key: ValueKey<String>('assessment-review-$assessmentId'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          bank.presentation.text('review_header'),
          style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
        ),
        OutlinedButton.icon(
          key: ValueKey('assessment-add-$assessmentId'),
          onPressed: busy ? null : () => unawaited(_edit(context, ref, null)),
          icon: const Icon(Icons.add),
          label: Text(text.text(StudioAssessmentTextIds.questionAdd)),
        ),
        if (_uncertain)
          OutlinedButton(
            onPressed: _writing ? null : () => unawaited(_recover()),
            child: Text(text.text(StudioAssessmentTextIds.refresh)),
          ),
        const SizedBox(height: 4),
        for (final id in const [
          'assessment.studio.checklist.answer_key',
          StudioAssessmentTextIds.checklistNoTrick,
          StudioAssessmentTextIds.checklistBalanced,
        ])
          Text('• ${text.text(id)}', style: t.bodySmall),
        const SizedBox(height: 8),
        for (final question in _questions)
          _DraftQuestionTile(
            question: question,
            text: text,
            approvedLabel: approvedLabel,
            duplicateMessage:
                question.presentation.optional('duplicate_subtest') ??
                (_duplicateQuestionIds.contains(question.id)
                    ? _duplicateMessage
                    : null),
            busy: busy,
            onApprove: () => _act(
              context,
              ref,
              (repo) => repo.approveDraftQuestion(assessmentId, question.id),
            ),
            onEdit: () => _edit(context, ref, question),
            onRegenerate: () => _act(
              context,
              ref,
              (repo) => repo.regenerateDraftQuestion(assessmentId, question.id),
            ),
            onReject: () => _reject(context, ref, question),
          ),
      ],
    );
  }
}

class _DraftQuestionTile extends StatelessWidget {
  const _DraftQuestionTile({
    required this.question,
    required this.text,
    required this.approvedLabel,
    required this.duplicateMessage,
    required this.busy,
    required this.onApprove,
    required this.onEdit,
    required this.onRegenerate,
    required this.onReject,
  });

  final StudioDraftQuestion question;
  final SurfaceTextBundle text;
  final String? approvedLabel;
  final String? duplicateMessage;
  final bool busy;
  final VoidCallback onApprove;
  final VoidCallback onEdit;
  final VoidCallback onRegenerate;
  final VoidCallback onReject;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Padding(
      key: ValueKey<String>('assessment-question-${question.id}'),
      padding: const EdgeInsets.only(top: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(
                  question.prompt,
                  style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
                ),
              ),
              if (question.isApproved && approvedLabel != null)
                Padding(
                  padding: const EdgeInsets.only(left: 8),
                  child: Chip(
                    key: ValueKey<String>('assessment-approved-${question.id}'),
                    avatar: const Icon(Icons.check_rounded, size: 16),
                    label: Text(approvedLabel!),
                    visualDensity: VisualDensity.compact,
                  ),
                ),
            ],
          ),
          for (var i = 0; i < question.options.length; i++)
            Row(
              children: [
                Icon(
                  question.correct.contains(i)
                      ? Icons.check_circle_rounded
                      : Icons.radio_button_unchecked,
                  size: 16,
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: question.options[i] is bool
                      ? _BooleanOption(
                          value: question.options[i] as bool,
                          label:
                              question.presentation.optional('label') ??
                              text.text(
                                'assessment.studio.question.kind.boolean',
                              ),
                        )
                      : Text(question.options[i] as String, style: t.bodySmall),
                ),
              ],
            ),
          if (question.presentation.optional('source') case final String source)
            Text(source, style: t.bodySmall),
          if (question.explanation.isNotEmpty)
            Text(question.explanation, style: t.bodySmall),
          if (question.presentation.optional('checklist') case final checklist?)
            Text(
              checklist,
              key: ValueKey('assessment-rephrase-checklist-${question.id}'),
              style: t.bodySmall,
            ),
          if (duplicateMessage case final message?)
            Text(
              message,
              key: ValueKey('assessment-duplicate-subtest-${question.id}'),
              style: t.bodySmall,
            ),
          Wrap(
            spacing: 4,
            children: [
              TextButton(
                key: ValueKey<String>('assessment-approve-${question.id}'),
                onPressed:
                    busy || question.isApproved || duplicateMessage != null
                    ? null
                    : onApprove,
                child: Text(text.text(StudioAssessmentTextIds.reviewApprove)),
              ),
              TextButton(
                key: ValueKey<String>('assessment-edit-${question.id}'),
                onPressed: busy ? null : onEdit,
                child: Text(text.text(StudioAssessmentTextIds.reviewEdit)),
              ),
              if (question.sourceBlockRef['lesson_id']
                  case final String lessonId when lessonId.trim().isNotEmpty)
                TextButton(
                  key: ValueKey<String>('assessment-regenerate-${question.id}'),
                  onPressed: busy ? null : onRegenerate,
                  child: Text(
                    text.text(StudioAssessmentTextIds.reviewRegenerate),
                  ),
                ),
              TextButton(
                key: ValueKey<String>('assessment-reject-${question.id}'),
                onPressed: busy ? null : onReject,
                child: Text(text.text(StudioAssessmentTextIds.reviewReject)),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _BooleanOption extends StatelessWidget {
  const _BooleanOption({required this.value, required this.label});
  final bool value;
  final String label;
  @override
  Widget build(BuildContext context) => Semantics(
    label: label,
    checked: value,
    enabled: false,
    child: ExcludeSemantics(child: Checkbox(value: value, onChanged: null)),
  );
}

class _QuestionEditorTargetChanged implements Exception {
  const _QuestionEditorTargetChanged();
}

class _QuestionEditDialog extends StatefulWidget {
  const _QuestionEditDialog({
    super.key,
    required this.creationId,
    required this.question,
    required this.text,
    required this.position,
    required this.isFamily,
    required this.onSave,
    required this.onRefresh,
    required this.onUncertain,
    required this.onResolved,
    required this.isContextCurrent,
  });
  final StudioDraftQuestion? question;
  final String creationId;
  final SurfaceTextBundle text;
  final int position;
  final bool isFamily;
  final Future<void> Function(String?, StudioQuestionEditRequest) onSave;
  final bool Function() isContextCurrent;
  final Future<StudioDraftQuestionEditorState> Function() onRefresh;
  final VoidCallback onUncertain, onResolved;
  @override
  State<_QuestionEditDialog> createState() => _QuestionEditDialogState();
}

class _QuestionEditDialogState extends State<_QuestionEditDialog> {
  late final _prompt = TextEditingController(
    text: widget.question?.prompt ?? '',
  );
  late final _explanation = TextEditingController(
    text: widget.question?.explanation ?? '',
  );
  late final _options = List.generate(
    widget.question != null && widget.question!.options.length > 4
        ? widget.question!.options.length
        : 4,
    (i) => TextEditingController(
      text:
          widget.question != null &&
              i < widget.question!.options.length &&
              widget.question!.options[i] is String
          ? widget.question!.options[i] as String
          : '',
    ),
  );
  late AssessmentQuestionKind _kind =
      widget.question?.kind ?? AssessmentQuestionKind.single;
  late Set<int> _correct = widget.question?.correct.toSet() ?? <int>{};
  late final List<bool> _booleanOptions =
      widget.question?.kind == AssessmentQuestionKind.boolean
      ? widget.question!.options.whereType<bool>().toList()
      : [true, false];
  bool _saving = false, _uncertain = false, _targetMissing = false;
  late String? _questionId = widget.question?.id;
  String? _message;
  StudioQuestionEditRequest? _lastRequest;
  late int _position = widget.position;

  StudioQuestionEditRequest _request() => StudioQuestionEditRequest(
    position: _position,
    kind: _kind,
    prompt: _prompt.text,
    options: _kind == AssessmentQuestionKind.boolean
        ? List<Object>.of(_booleanOptions)
        : [for (final option in _options) option.text],
    explanation: _explanation.text,
    sourceBlockRef: const {},
    correct: _correct.toList()..sort(),
    source: widget.question?.source,
  );

  String _failure(Object error, {bool checking = false}) {
    if (error is _QuestionEditorTargetChanged) {
      return widget.text.text('assessment.studio.question.draft_changed');
    }
    if (error is StudioAssessmentRefusal) return error.message;
    return widget.text.text(
      checking
          ? 'assessment.studio.question.save_check_failed'
          : 'assessment.studio.question.save_retry',
    );
  }

  void checkContext() {
    if (!mounted || widget.isContextCurrent()) return;
    setState(() {
      _targetMissing = true;
      _message = _failure(const _QuestionEditorTargetChanged());
    });
  }

  bool _matches(
    StudioDraftQuestion question,
    StudioQuestionEditRequest request,
  ) =>
      question.kind == request.kind &&
      question.prompt == request.prompt &&
      listEquals(question.options, request.options) &&
      question.explanation == request.explanation &&
      mapEquals(question.sourceBlockRef, request.sourceBlockRef) &&
      listEquals(question.correct, request.correct);

  bool _sameRequest(StudioQuestionEditRequest a, StudioQuestionEditRequest b) =>
      a.kind == b.kind &&
      a.prompt == b.prompt &&
      listEquals(a.options, b.options) &&
      a.explanation == b.explanation &&
      mapEquals(a.sourceBlockRef, b.sourceBlockRef) &&
      listEquals(a.correct, b.correct);

  bool _reconcile(StudioDraftQuestionEditorState current) {
    final request = _lastRequest;
    final unresolvedPosition = _uncertain ? request?.position : null;
    final saved = current.questions
        .where(
          (q) => _questionId != null
              ? q.id == _questionId
              : q.id == widget.creationId,
        )
        .firstOrNull;
    if (_questionId == null &&
        saved != null &&
        request != null &&
        !_matches(saved, request)) {
      throw const _QuestionEditorTargetChanged();
    }
    if (_uncertain &&
        saved != null &&
        request != null &&
        _matches(saved, request)) {
      _questionId = saved.id;
      _position = saved.position;
      _uncertain = false;
      widget.onResolved();
      if (_sameRequest(_request(), request)) {
        Navigator.pop(context, true);
        return true;
      }
    }
    if (_questionId != null) {
      _uncertain = false;
      _lastRequest = null;
      widget.onResolved();
    }
    if (_questionId != null && saved == null) {
      throw const _QuestionEditorTargetChanged();
    }
    if (_questionId == null) {
      _position =
          unresolvedPosition ??
          current.questions.fold<int>(
                0,
                (max, q) => q.position > max ? q.position : max,
              ) +
              1;
    }
    return false;
  }

  Future<void> _save() async {
    if (_saving) return;
    checkContext();
    if (_targetMissing) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _saving = true;
      _message = null;
    });
    var writing = false;
    try {
      final current = await widget.onRefresh();
      if (!mounted) return;
      if (_reconcile(current)) return;
      final currentRequest = _request();
      final request = _questionId == null && _uncertain && _lastRequest != null
          ? _lastRequest!
          : currentRequest;
      _lastRequest = request;
      writing = true;
      await widget.onSave(_questionId, request);
      if (!mounted) return;
      _questionId ??= widget.creationId;
      _uncertain = false;
      widget.onResolved();
      if (!_sameRequest(currentRequest, request)) {
        _lastRequest = currentRequest;
        await widget.onSave(_questionId, currentRequest);
        if (!mounted) return;
      }
      Navigator.pop(context, true);
    } catch (error) {
      if (!mounted) return;
      if (error is _QuestionEditorTargetChanged ||
          (error is StudioAssessmentRefusal &&
              (error.code == StudioAssessmentRefusalCodes.noDraft ||
                  error.code == 'question_changed'))) {
        setState(() {
          _targetMissing = true;
          _message = _failure(error);
        });
      } else if (writing && studioQuestionWriteNeedsReadback(error)) {
        _uncertain = true;
        widget.onUncertain();
        await _readBack();
      } else {
        if (writing) {
          _uncertain = false;
          _lastRequest = null;
          widget.onResolved();
        }
        setState(() => _message = _failure(error, checking: !writing));
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _readBack() async {
    try {
      final current = await widget.onRefresh();
      if (!mounted || _reconcile(current)) return;
      setState(
        () => _message = widget.text.text(
          'assessment.studio.question.save_retry',
        ),
      );
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _targetMissing =
            error is _QuestionEditorTargetChanged ||
            (error is StudioAssessmentRefusal &&
                error.code == StudioAssessmentRefusalCodes.noDraft);
        _message = _failure(error, checking: true);
      });
    }
  }

  @override
  void dispose() {
    for (final controller in [_prompt, _explanation, ..._options]) {
      controller.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final text = widget.text;
    final boolean = _kind == AssessmentQuestionKind.boolean;
    final helpId = 'assessment.studio.question.${_kind.wire}.help';
    final optionsValid = boolean
        ? !widget.isFamily &&
              _booleanOptions.length == 2 &&
              _booleanOptions.toSet().length == 2
        : _options.length >= 4 &&
              _options.every((c) => c.text.trim().isNotEmpty);
    final keyValid =
        _correct.isNotEmpty &&
        (_kind == AssessmentQuestionKind.multi || _correct.length == 1) &&
        _correct.every(
          (i) =>
              i >= 0 &&
              i < (boolean ? _booleanOptions.length : _options.length),
        );
    final explanationValid =
        widget.isFamily || _explanation.text.trim().isNotEmpty;
    final promptValid = _prompt.text.trim().isNotEmpty;
    final invalidId =
        !promptValid && text.has('assessment.studio.question.missing_prompt')
        ? 'assessment.studio.question.missing_prompt'
        : !optionsValid
        ? 'assessment.studio.question.invalid_options'
        : !keyValid
        ? 'assessment.studio.question.invalid_key'
        : !explanationValid
        ? 'assessment.studio.question.missing_explanation'
        : null;
    final catalogReady =
        text.has(helpId) && (invalidId == null || text.has(invalidId));
    final valid =
        !_saving &&
        !_targetMissing &&
        promptValid &&
        catalogReady &&
        optionsValid &&
        keyValid &&
        explanationValid;
    return PopScope(
      canPop: !_saving,
      child: AlertDialog(
        title: Text(
          text.text(
            widget.question == null
                ? StudioAssessmentTextIds.questionAdd
                : StudioAssessmentTextIds.questionEditTitle,
          ),
        ),
        content: ExcludeFocus(
          excluding: _saving,
          child: AbsorbPointer(
            absorbing: _saving,
            child: SingleChildScrollView(
              child: SizedBox(
                width: 520,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (catalogReady) ...[
                      Text(
                        text.text(helpId),
                        key: const ValueKey('assessment-edit-kind-help'),
                      ),
                    ] else
                      StudioAsyncState(
                        text: text,
                        loading: false,
                        onRetry: () => unawaited(_save()),
                      ),
                    TextField(
                      key: const ValueKey('assessment-edit-prompt'),
                      controller: _prompt,
                      readOnly: _targetMissing,
                      maxLines: null,
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(
                        labelText: text.text(
                          StudioAssessmentTextIds.questionPromptLabel,
                        ),
                      ),
                    ),
                    DropdownButtonFormField<AssessmentQuestionKind>(
                      key: const ValueKey('assessment-edit-kind'),
                      initialValue: _kind,
                      decoration: InputDecoration(
                        labelText: text.text(
                          StudioAssessmentTextIds.questionKindLabel,
                        ),
                      ),
                      items: [
                        for (final kind in AssessmentQuestionKind.values)
                          if (!widget.isFamily ||
                              kind != AssessmentQuestionKind.boolean ||
                              _kind == kind)
                            DropdownMenuItem(
                              value: kind,
                              child: Text(
                                text.text(
                                  'assessment.studio.question.kind.${kind.wire}',
                                ),
                              ),
                            ),
                      ],
                      onChanged: _targetMissing
                          ? null
                          : (kind) {
                              if (kind != null) {
                                setState(() {
                                  _kind = kind;
                                  _correct = {};
                                });
                              }
                            },
                    ),
                    for (
                      var i = 0;
                      i < (boolean ? _booleanOptions.length : _options.length);
                      i++
                    )
                      Row(
                        children: [
                          Semantics(
                            label: text.text(
                              StudioAssessmentTextIds.questionCorrectOption,
                            ),
                            child: Checkbox(
                              key: ValueKey('assessment-edit-correct-$i'),
                              value: _correct.contains(i),
                              onChanged: _targetMissing
                                  ? null
                                  : (value) => setState(() {
                                      if (value == true) {
                                        if (_kind !=
                                            AssessmentQuestionKind.multi) {
                                          _correct.clear();
                                        }
                                        _correct.add(i);
                                      } else {
                                        _correct.remove(i);
                                      }
                                    }),
                            ),
                          ),
                          Expanded(
                            child: boolean
                                ? _BooleanOption(
                                    value: _booleanOptions[i],
                                    label: text.text(
                                      'assessment.studio.question.kind.boolean',
                                    ),
                                  )
                                : TextField(
                                    key: ValueKey('assessment-edit-option-$i'),
                                    controller: _options[i],
                                    readOnly: _targetMissing,
                                    onChanged: (_) => setState(() {}),
                                    decoration: InputDecoration(
                                      labelText: text.text(
                                        StudioAssessmentTextIds
                                            .questionOptionLabel,
                                      ),
                                    ),
                                  ),
                          ),
                        ],
                      ),
                    TextField(
                      key: const ValueKey('assessment-edit-explanation'),
                      controller: _explanation,
                      readOnly: _targetMissing,
                      maxLines: null,
                      onChanged: (_) => setState(() {}),
                      decoration: InputDecoration(
                        labelText: text.text(
                          StudioAssessmentTextIds.questionExplanationLabel,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
        actions: [
          if (catalogReady && invalidId != null)
            SizedBox(
              width: double.infinity,
              child: Semantics(
                liveRegion: true,
                child: Text(
                  text.text(invalidId),
                  key: const ValueKey('assessment-edit-validation'),
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
              ),
            ),
          if (_message case final message?) Text(message),
          TextButton(
            onPressed: _saving ? null : () => Navigator.pop(context, false),
            child: Text(text.text(StudioAssessmentTextIds.questionCancel)),
          ),
          TextButton(
            key: const ValueKey('assessment-edit-save'),
            onPressed: valid ? () => unawaited(_save()) : null,
            child: Text(text.text(StudioAssessmentTextIds.questionSave)),
          ),
        ],
      ),
    );
  }
}
