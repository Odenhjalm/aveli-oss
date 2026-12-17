import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show AssessmentScope, SurfaceTextBundle;
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_review_panel.dart';
import 'package:aveli/features/studio/presentation/studio_credential_forms.dart';
import 'package:aveli/features/pro/operator/pro_operator_page.dart'
    show ProReviewEntry;
import 'package:aveli/features/studio/presentation/studio_diploma_requirements_panel.dart';
import 'package:aveli/features/studio/presentation/studio_practice_panel.dart';
import 'package:aveli/features/studio/presentation/studio_draft_bank_review.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

const _recoveryDelays = [
  Duration(seconds: 1),
  Duration(seconds: 3),
  Duration(seconds: 10),
];

bool _transientAssessmentRead(Object error) {
  Object? cause = error;
  for (var depth = 0; depth < 8 && cause is AppFailure; depth++) {
    cause = cause.original;
  }
  if (cause is TimeoutException) return true;
  if (cause is! DioException) return false;
  return switch (cause.type) {
    DioExceptionType.connectionTimeout ||
    DioExceptionType.sendTimeout ||
    DioExceptionType.receiveTimeout ||
    DioExceptionType.connectionError => true,
    DioExceptionType.badResponse => const {
      500,
      502,
      503,
      504,
    }.contains(cause.response?.statusCode),
    _ => false,
  };
}

class _ResultRead {
  Future<void>? pending;
  Timer? timer;
  Completer<void>? waiting;
  ProviderSubscription<Object?>? subscription;
  late VoidCallback start;
  int failures = 0;
  bool done = false;
  bool stopped = false;
  bool needsCourse = false;

  void wake() {
    timer?.cancel();
    timer = null;
    final waiter = waiting;
    waiting = null;
    if (waiter != null && !waiter.isCompleted) waiter.complete();
  }

  void close() {
    stopped = true;
    wake();
    subscription?.close();
    subscription = null;
  }
}

typedef _DraftTarget = ({
  String assessmentId,
  String? courseId,
  String? versionId,
});

enum StudioAssessmentArea { step, family, combined }

Set<_DraftTarget> _draftTargets(
  StudioCourseAssessmentsPayload payload,
  StudioAssessmentArea area,
) {
  final family = payload.family;
  return {
    for (final row in payload.assessments)
      if (row.draftVersion case final version?
          when area != StudioAssessmentArea.family)
        (
          assessmentId: row.assessment.id,
          courseId: null,
          versionId: version.id,
        ),
    if (area != StudioAssessmentArea.step &&
        (family == null || family.isLastCourse) &&
        payload.familyAssessment?.draftVersion != null)
      (
        assessmentId: payload.familyAssessment!.assessment.id,
        courseId: null,
        versionId: payload.familyAssessment!.draftVersion!.id,
      ),
    if (area != StudioAssessmentArea.family &&
        family != null &&
        (!family.isLastCourse || area == StudioAssessmentArea.step) &&
        family.diplomaAssessment != null &&
        payload.familyShare != null &&
        payload.generation?.familyShare != null)
      (
        assessmentId: family.diplomaAssessment!.id,
        courseId: payload.courseId,
        versionId: null,
      ),
  };
}

class StudioAssessmentWindowPage extends StatelessWidget {
  const StudioAssessmentWindowPage({
    super.key,
    required this.courseId,
    this.courseTitle,
    this.reviewAssessmentId,
  });

  final String courseId;
  final String? reviewAssessmentId;

  final String? courseTitle;

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    showHomeAction: false,
    useBasePage: false,
    body: SingleChildScrollView(
      key: const ValueKey<String>('assessment-window-scroll'),
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
      child: StudioAssessmentWindow(
        key: ValueKey<String>('assessment-window-$courseId'),
        courseId: courseId,
        courseTitle: courseTitle,
        reviewAssessmentId: reviewAssessmentId,
      ),
    ),
  );
}

class StudioAssessmentWindow extends ConsumerStatefulWidget {
  const StudioAssessmentWindow({
    super.key,
    required this.courseId,
    this.courseTitle,
    this.reviewAssessmentId,
    this.area = StudioAssessmentArea.combined,
  });

  final StudioAssessmentArea area;
  final String courseId;
  final String? reviewAssessmentId;
  final String? courseTitle;

  @override
  ConsumerState<StudioAssessmentWindow> createState() =>
      _StudioAssessmentWindowState();
}

class _StudioAssessmentWindowState
    extends ConsumerState<StudioAssessmentWindow> {
  String? _runId;
  Timer? _runPoll;
  int _windowEpoch = 0;
  int _pollEpoch = 0;
  ProviderSubscription<AsyncValue<StudioGenerationRun>>? _runSubscription;
  ProviderSubscription<String?>? _sessionSubscription;
  String? _sessionKey;
  int _runFailures = 0;
  bool _terminalAccepted = false;
  bool _runStopped = false;
  int _resultEpoch = 0;
  bool _courseResultPending = false;
  bool _sessionResultPending = false;
  int _versionReconciliations = 0;
  final _resultReads = <String, _ResultRead>{};
  final _resultBanks = <String, _DraftTarget>{};

  StudioGenerationRun? _terminalRun;

  bool _ownRun = false;
  bool _commandBusy = false;
  final _bankWriteBlocks = <String>{};
  final _publicationAwaitingRead = <String, StudioCourseAssessmentRow>{};
  final _reviewDestination = GlobalKey();
  bool _reviewDestinationShown = false;
  bool get _busy =>
      _commandBusy || _courseResultPending || _bankWriteBlocks.isNotEmpty;

  int _familyDraw = 20;

  int? _diplomaDrawChoice;
  bool _refreshedOnOpen = false;

  final Set<({String assessmentId, String? courseId})> _shownBanks = {};

  final _retiredBanks = <String>{};

  void _retireBank(String assessmentId) {
    _retiredBanks.add(assessmentId);
    _shownBanks.removeWhere((bank) => bank.assessmentId == assessmentId);
  }

  @override
  void initState() {
    super.initState();
    _sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    _sessionSubscription = ref.listenManual(
      authSessionScopeProvider.select((scope) => scope.cacheKey),
      (previous, next) {
        if (next == _sessionKey) return;
        _resetWindow();
        _sessionKey = next;
        _sessionResultPending = true;
        scheduleMicrotask(() {
          if (!mounted || _sessionKey != next) return;
          setState(() {});
          if (next != null) _beginResultRecovery();
        });
      },
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _refreshedOnOpen) return;
      _refreshedOnOpen = true;
      final provider = studioCourseAssessmentsProvider(widget.courseId);
      if (!ref.read(provider).isLoading) ref.invalidate(provider);
    });
  }

  @override
  void didUpdateWidget(StudioAssessmentWindow oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.courseId != widget.courseId) {
      final sessionPending = _sessionResultPending;
      _resetWindow();
      if (sessionPending) {
        _sessionResultPending = true;
        final epoch = _windowEpoch;
        scheduleMicrotask(() {
          if (mounted && epoch == _windowEpoch && _sessionKey != null) {
            _beginResultRecovery();
          }
        });
      }
    }
    if (oldWidget.reviewAssessmentId != widget.reviewAssessmentId) {
      _reviewDestinationShown = false;
    }
  }

  @override
  void dispose() {
    _resetWindow();
    _sessionSubscription?.close();
    super.dispose();
  }

  void _resetWindow() {
    _windowEpoch += 1;
    _pollEpoch += 1;
    _runPoll?.cancel();
    _runPoll = null;
    _runSubscription?.close();
    _runSubscription = null;
    _cancelResultReads();
    _sessionResultPending = false;
    _runId = null;
    _terminalRun = null;
    _terminalAccepted = false;
    _runStopped = false;
    _ownRun = false;
    _commandBusy = false;
    _bankWriteBlocks.clear();
    _publicationAwaitingRead.clear();
    _shownBanks.clear();
    _retiredBanks.clear();
    _diplomaDrawChoice = null;
    _familyDraw = 20;
    _reviewDestinationShown = false;
  }

  void _cancelResultReads() {
    _resultEpoch += 1;
    for (final read in _resultReads.values) {
      read.close();
    }
    _resultReads.clear();
    _resultBanks.clear();
    _courseResultPending = false;
  }

  void _invalidateAll() {
    final course = studioCourseAssessmentsProvider(widget.courseId);
    final familyId = ref.read(course).valueOrNull?.courseFamilyId;
    if (familyId != null) {
      ref.invalidate(studioDiplomaOverviewProvider(familyId));
    }
    if (!ref.read(course).isLoading) ref.invalidate(course);
    for (final bank in _shownBanks) {
      if (bank.courseId case final courseId?) {
        final provider = studioCourseDraftBankProvider((
          assessmentId: bank.assessmentId,
          courseId: courseId,
        ));
        if (!ref.read(provider).isLoading) ref.invalidate(provider);
      } else {
        final provider = studioDraftBankProvider(bank.assessmentId);
        if (!ref.read(provider).isLoading) ref.invalidate(provider);
      }
    }
  }

  SurfaceTextBundle? _text() =>
      ref
          .read(studioCourseAssessmentsProvider(widget.courseId))
          .valueOrNull
          ?.text ??
      ref.read(assessmentPresentationTextsProvider).valueOrNull;

  bool _rowCurrent(
    StudioCourseAssessmentRow expected, {
    bool allowUnloaded = false,
  }) {
    final payload = ref
        .read(studioCourseAssessmentsProvider(widget.courseId))
        .valueOrNull;
    if (payload == null) return allowUnloaded;
    for (final row in [
      ...payload.assessments,
      if (payload.familyAssessment case final family?) family,
    ]) {
      if (row.assessment.id == expected.assessment.id) {
        return row.draftVersion?.id == expected.draftVersion?.id;
      }
    }
    return false;
  }

  Future<void> _guard(
    BuildContext context,
    Future<void> Function(bool Function() current) act, {
    StudioCourseAssessmentRow? row,
  }) async {
    if (_busy) return;
    final epoch = _windowEpoch;
    bool windowCurrent() => mounted && _windowEpoch == epoch;
    bool current() => windowCurrent() && (row == null || _rowCurrent(row));
    if (!current()) return;
    setState(() => _commandBusy = true);
    try {
      await act(current);
    } catch (error) {
      if (!current() || !context.mounted) return;
      final text = _text();
      if (text == null) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(studioCommandFailure(error, text)),
          action: SnackBarAction(
            label: text.text(StudioAssessmentTextIds.refresh),
            onPressed: _invalidateAll,
          ),
        ),
      );
      if (error is StudioAssessmentRefusal) _invalidateAll();
    } finally {
      if (windowCurrent()) setState(() => _commandBusy = false);
    }
  }

  void _acknowledge(String? message) {
    if (!mounted || message == null) return;
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(message)));
  }

  void _startPolling(String runId) {
    _runPoll?.cancel();
    _runPoll = null;
    _runSubscription?.close();
    _cancelResultReads();
    final epoch = ++_pollEpoch;
    final windowEpoch = _windowEpoch;
    final courseId = widget.courseId;
    final sessionKey = _sessionKey;
    bool current() =>
        mounted &&
        epoch == _pollEpoch &&
        windowEpoch == _windowEpoch &&
        courseId == widget.courseId &&
        sessionKey == _sessionKey &&
        _runId == runId;
    setState(() {
      _runId = runId;
      _terminalRun = null;
      _runFailures = 0;
      _runStopped = false;
      _terminalAccepted = false;
    });
    final provider = studioGenerationRunProvider(runId);
    void accept(AsyncValue<StudioGenerationRun> value) {
      if (!current() || value.isLoading || _terminalAccepted) return;
      _runPoll?.cancel();
      _runPoll = null;
      if (value.hasError) {
        final retry = _transientAssessmentRead(value.error!);
        if (!retry || _runFailures >= _recoveryDelays.length) {
          _runStopped = true;
          return;
        }
        final delay = _recoveryDelays[_runFailures++];
        _runPoll = Timer(delay, () {
          if (current()) _retryRun();
        });
        return;
      }
      final run = value.valueOrNull;
      if (run == null || run.id != runId) return;
      _runFailures = 0;
      _runStopped = false;
      if (run.status.isTerminal) {
        _terminalAccepted = true;
        scheduleMicrotask(() {
          if (current()) _onRunTerminal(run, epoch);
        });
      } else {
        _runPoll = Timer(const Duration(seconds: 3), () {
          if (current()) _retryRun();
        });
      }
    }

    _runSubscription = ref.listenManual(provider, (_, next) => accept(next));
    accept(ref.read(provider));
  }

  void _retryRun({bool manual = false}) {
    final runId = _runId;
    if (runId == null || _terminalAccepted) return;
    final provider = studioGenerationRunProvider(runId);
    if (ref.read(provider).isLoading) return;
    _runPoll?.cancel();
    _runPoll = null;
    if (manual && _runStopped) {
      _runFailures = 0;
      _runStopped = false;
    }
    ref.invalidate(provider);
  }

  void _onRunTerminal(StudioGenerationRun run, int epoch) {
    if (!mounted || epoch != _pollEpoch || _runId != run.id) return;
    _runPoll?.cancel();
    _runPoll = null;
    _runSubscription?.close();
    _runSubscription = null;
    setState(() {
      _terminalRun = run;
      _runId = null;
    });
    _beginResultRecovery();
  }

  void _retryWindow() {
    final catalog = ref.read(assessmentPresentationTextsProvider);
    if (catalog.hasError && !catalog.isLoading) {
      ref.invalidate(assessmentPresentationTextsProvider);
    }
    if (_sessionKey == null && _sessionResultPending) return;
    if (_runId != null) _retryRun(manual: true);
    final courseRead = _resultReads['course'];
    if (courseRead?.done == true &&
        ref.read(studioCourseAssessmentsProvider(widget.courseId)).hasError) {
      courseRead!.done = false;
      _courseResultPending = true;
    }
    final pending = _resultReads.values.where((read) => !read.done).toList();
    if (pending.any((read) => read.needsCourse)) {
      _beginResultRecovery();
    } else if (pending.isNotEmpty) {
      for (final read in pending) {
        _retryResultRead(read);
      }
    } else {
      _invalidateAll();
    }
  }

  void _retryResultRead(_ResultRead read) {
    if (read.stopped || read.done) return;
    if (read.waiting != null) {
      read.wake();
    } else if (read.pending == null) {
      read.failures = 0;
      read.start();
    }
  }

  void _beginResultRecovery({bool reconcileVersion = false}) {
    if (reconcileVersion) {
      final course = _resultReads['course'];
      if (course != null && course.done && !course.stopped) {
        course.done = false;
        _courseResultPending = true;
        _retryResultRead(course);
      }
      return;
    }
    _versionReconciliations = 0;
    _cancelResultReads();
    _courseResultPending = true;
    final epoch = _resultEpoch;
    final windowEpoch = _windowEpoch;
    final pollEpoch = _pollEpoch;
    final courseId = widget.courseId;
    final sessionKey = _sessionKey;
    final terminalId = _terminalRun?.id;
    bool current() =>
        mounted &&
        epoch == _resultEpoch &&
        windowEpoch == _windowEpoch &&
        pollEpoch == _pollEpoch &&
        courseId == widget.courseId &&
        sessionKey == _sessionKey &&
        terminalId == _terminalRun?.id;
    _recoverRead(
      'course',
      studioCourseAssessmentsProvider(courseId),
      current,
      (payload) {
        if (payload.text.isEmpty) throw StateError('Missing studio catalog');
        _courseResultPending = false;
        _sessionResultPending = false;
        _recoverBanks(payload, current);
        setState(() {});
      },
      changed: (payload) => _recoverBanks(payload, current),
    );
  }

  void _recoverBanks(
    StudioCourseAssessmentsPayload payload,
    bool Function() current,
  ) {
    final targets = _draftTargets(payload, widget.area);
    for (final entry in _resultBanks.entries.toList()) {
      if (!targets.contains(entry.value)) {
        _resultReads.remove(entry.key)?.close();
        _resultBanks.remove(entry.key);
      }
    }
    for (final target in targets) {
      final key =
          '${target.assessmentId}:${target.courseId}:${target.versionId}';
      _resultBanks[key] = target;
      final provider = target.courseId == null
          ? studioDraftBankProvider(target.assessmentId)
          : studioCourseDraftBankProvider((
              assessmentId: target.assessmentId,
              courseId: target.courseId!,
            ));
      bool bankCurrent() {
        if (!current()) return false;
        final state = ref.read(
          studioCourseAssessmentsProvider(widget.courseId),
        );
        return state.valueOrNull != null &&
            _draftTargets(state.valueOrNull!, widget.area).contains(target);
      }

      _recoverRead(key, provider, bankCurrent, (bank) {
        if (target.versionId != null && bank.version.id != target.versionId) {
          _resultReads[key]!.needsCourse = true;
          if (_versionReconciliations == 0) {
            _versionReconciliations += 1;
            scheduleMicrotask(() {
              if (current()) _beginResultRecovery(reconcileVersion: true);
            });
          }
          throw StateError('Draft version changed during result read');
        }
      });
    }
  }

  void _recoverRead<T>(
    String key,
    AutoDisposeFutureProvider<T> provider,
    bool Function() current,
    void Function(T) received, {
    void Function(T)? changed,
  }) {
    if (_resultReads.containsKey(key)) return;
    final read = _ResultRead();
    _resultReads[key] = read;
    final container = ProviderScope.containerOf(context, listen: false);
    Future<void> perform() async {
      while (current() && !read.stopped) {
        try {
          final existed = container.exists(provider);
          read.subscription ??= ref.listenManual<AsyncValue<T>>(provider, (
            _,
            next,
          ) {
            if (!read.done || read.stopped || next.isLoading || next.hasError) {
              return;
            }
            final value = next.valueOrNull;
            if (value == null || changed == null) return;
            scheduleMicrotask(() {
              if (current() && !read.stopped) {
                changed(value);
                setState(() {});
              }
            });
          });
          if (existed) {
            if (ref.read(provider).isLoading) {
              try {
                await ref.read(provider.future);
              } catch (_) {
              }
            }
            if (!current() || read.stopped) return;
            ref.invalidate(provider);
          }
          final result = await ref.read(provider.future);
          if (!current() || read.stopped) return;
          received(result);
          read.done = true;
          return;
        } catch (error) {
          if (!current() || read.stopped) return;
          if (!_transientAssessmentRead(error) ||
              read.failures >= _recoveryDelays.length) {
            return;
          }
          final waiter = Completer<void>();
          read.waiting = waiter;
          read.timer = Timer(_recoveryDelays[read.failures++], read.wake);
          await waiter.future;
        }
      }
    }

    read.start = () {
      if (!current() || read.stopped || read.pending != null || read.done) {
        return;
      }
      read.pending = perform().whenComplete(() {
        read.pending = null;
        if (current() && !read.stopped) setState(() {});
      });
    };
    read.start();
  }

  bool _bankRecovering(String assessmentId, String? courseId) =>
      _resultBanks.entries.any(
        (entry) =>
            entry.value.assessmentId == assessmentId &&
            entry.value.courseId == courseId &&
            _resultReads[entry.key]?.done == false,
      );

  void _retryBank(String assessmentId, String? courseId) {
    for (final entry in _resultBanks.entries) {
      if (entry.value.assessmentId == assessmentId &&
          entry.value.courseId == courseId) {
        final read = _resultReads[entry.key]!;
        if (!read.done) {
          if (read.needsCourse) {
            _beginResultRecovery();
          } else {
            _retryResultRead(read);
          }
          return;
        }
      }
    }
    final provider = courseId == null
        ? studioDraftBankProvider(assessmentId)
        : studioCourseDraftBankProvider((
            assessmentId: assessmentId,
            courseId: courseId,
          ));
    if (!ref.read(provider).isLoading) ref.invalidate(provider);
  }

  Future<void> _requestRun(BuildContext context) =>
      _guard(context, (current) async {
        StudioGenerationRunReceipt receipt;
        try {
          receipt = await ref
              .read(studioAssessmentsRepositoryProvider)
              .requestGenerationRun(widget.courseId);
        } catch (_) {
          if (current()) _beginResultRecovery();
          rethrow;
        }
        if (!current()) return;
        _acknowledge(
          receipt.presentation.optional('reused') ??
              receipt.presentation.text('status'),
        );
        _ownRun = !receipt.reused;
        _startPolling(receipt.runId);
        _invalidateAll();
      });

  Future<void> _requestStep(BuildContext context) =>
      _guard(context, (current) async {
        StudioAssessmentStepReceipt receipt;
        try {
          receipt = await ref
              .read(studioAssessmentsRepositoryProvider)
              .requestAssessmentStep(widget.courseId);
        } catch (_) {
          if (current()) _beginResultRecovery();
          rethrow;
        }
        if (!current()) return;
        _acknowledge(
          receipt.presentation.optional('reused') ??
              receipt.presentation.text('status'),
        );
        if (receipt.status.isTerminal) {
          setState(() => _terminalRun = receipt.run);
          _beginResultRecovery();
        } else {
          _ownRun = !receipt.reused;
          _startPolling(receipt.runId);
        }
        if (!receipt.status.isTerminal) _invalidateAll();
      });

  Future<void> _delete(BuildContext context, StudioCourseAssessmentRow row) =>
      _guard(context, (current) async {
        await ref
            .read(studioAssessmentsRepositoryProvider)
            .deleteAssessment(row.assessment.id);
        if (!current()) return;
        _acknowledge(
          _text()?.textOrNull(StudioAssessmentTextIds.placementDeleted),
        );
        _retireBank(row.assessment.id);
        _invalidateAll();
      }, row: row);

  Future<void> _newVersion(
    BuildContext context,
    StudioCourseAssessmentRow row,
  ) => _guard(context, (current) async {
    final result = await ref
        .read(studioAssessmentsRepositoryProvider)
        .createAssessmentVersion(row.assessment.id);
    if (!current()) return;
    _acknowledge(result.presentation.text('status'));
    _invalidateAll();
  }, row: row);

  Future<void> _createFamilyPlacement(
    BuildContext context, {
    required String courseFamilyId,
    required String title,
    required int draw,
  }) => _guard(context, (current) async {
    final result = await ref
        .read(studioAssessmentsRepositoryProvider)
        .putAssessment(
          const Uuid().v4(),
          StudioAssessmentPutRequest(
            scope: AssessmentScope.family,
            courseFamilyId: courseFamilyId,
            title: title,
            servedQuestionCount: draw,
          ),
        );
    if (!current()) return;
    _acknowledge(result.presentation.text('status'));
    _invalidateAll();
  });

  Future<void> _updateDraw(
    BuildContext context,
    StudioAssessment assessment,
    int draw,
  ) => _guard(context, (current) async {
    final result = await ref
        .read(studioAssessmentsRepositoryProvider)
        .putAssessment(
          assessment.id,
          StudioAssessmentPutRequest(
            scope: assessment.scope,
            courseFamilyId: assessment.courseFamilyId,
            courseId: assessment.courseId,
            lessonId: assessment.lessonId,
            title: assessment.title,
            servedQuestionCount: draw,
          ),
        );
    if (!current()) return;
    _acknowledge(result.presentation.text('status'));
    _invalidateAll();
  });

  Future<void> _publish(BuildContext context, StudioCourseAssessmentRow row) =>
      _guard(context, (current) async {
        StudioAssessmentVersion result;
        try {
          result = await ref
              .read(studioAssessmentsRepositoryProvider)
              .publishAssessment(
                row.assessment.id,
                review: row.review,
                commandId: row.review == null ? null : const Uuid().v4(),
              );
        } catch (_) {
          if (!current()) return;
          _publicationAwaitingRead[row.assessment.id] = row;
          _invalidateAll();
          rethrow;
        }
        if (!current()) return;
        _acknowledge(result.presentation.text('status'));
        _retireBank(row.assessment.id);
        _invalidateAll();
      }, row: row);

  Future<void> _putDefinition(
    BuildContext context,
    String courseFamilyId,
    StudioCredentialDefinitionPutRequest request,
  ) => _guard(context, (current) async {
    final result = await ref
        .read(studioAssessmentsRepositoryProvider)
        .putCredentialDefinition(courseFamilyId, request);
    if (!current()) return;
    _acknowledge(result.presentation.text('status'));
    _invalidateAll();
  });

  void _onBankAbsent(String assessmentId) {
    if (!mounted) return;
    _retireBank(assessmentId);
    _bankWriteBlocks.removeWhere(
      (key) => key == assessmentId || key.startsWith('$assessmentId:'),
    );
    _invalidateAll();
  }

  void _onBankWriteState(String assessmentId, bool blocked) {
    if (!mounted) return;
    setState(() {
      if (blocked) {
        _bankWriteBlocks.add(assessmentId);
      } else {
        _bankWriteBlocks.remove(assessmentId);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final courseId = widget.courseId;
    final windowEpoch = _windowEpoch;
    bool current() => mounted && _windowEpoch == windowEpoch;
    final state = ref.watch(studioCourseAssessmentsProvider(courseId));
    final payload = state.valueOrNull;
    if (_sessionResultPending || state.hasError || payload == null) {
      return StudioAsyncState(
        retryRefusals: true,
        loading: state.isLoading,
        error: state.error,
        onRetry: _retryWindow,
      );
    }
    if (payload.text.isEmpty) {
      return StudioAsyncState(
        retryRefusals: true,
        loading: false,
        onRetry: _retryWindow,
      );
    }
    final text = payload.text;
    final t = Theme.of(context).textTheme;
    final family = payload.family;
    final courseFamilyId = payload.courseFamilyId;
    if (courseFamilyId == null || (family?.isIntroCourse ?? false)) {
      return const SizedBox.shrink(
        key: ValueKey<String>('assessment-window-absent'),
      );
    }
    final showStep = widget.area != StudioAssessmentArea.family;
    final showDiplomaPart =
        widget.area != StudioAssessmentArea.step &&
        (family == null || family.isLastCourse);
    final ineligibleOnStep = showDiplomaPart
        ? null
        : family?.presentation.optional('ineligible');
    final generation = payload.generation;
    final familyReviewLocked =
        payload.familyAssessment?.review?.editable == false;

    final runId = _runId;
    final runState = runId == null
        ? null
        : ref.watch(studioGenerationRunProvider(runId));
    final polled = runState?.valueOrNull;
    final pollEpoch = _pollEpoch;
    final active = generation?.activeRun;
    if (active != null &&
        _runId == null &&
        _runPoll == null &&
        _terminalRun?.id != active.id) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!current() || _runId != null || pollEpoch != _pollEpoch) return;
        _ownRun = false;
        _startPolling(active.id);
      });
    }
    final polling = polled != null && !polled.status.isTerminal;
    final latest = generation?.latestRun;
    final terminal = _terminalRun;
    final terminalReviewedOut =
        terminal != null &&
        generation != null &&
        latest == null &&
        !state.isLoading &&
        (terminal.unapprovedDraftCount ?? 0) > 0;
    final shownRun = polling
        ? polled
        : latest != null &&
              (terminal == null ||
                  latest.id != terminal.id ||
                  latest.status.isTerminal)
        ? latest
        : terminalReviewedOut
        ? null
        : terminal;
    final canGenerate =
        !_busy &&
        !polling &&
        runId == null &&
        (generation?.canGenerate ?? true);
    final staleActive =
        terminal != null && generation?.activeRun?.id == terminal.id;
    final blocked = ((polling || runId != null) && _ownRun) || staleActive
        ? null
        : generation?.blocked;

    final courseSubtest = payload.assessments
        .cast<StudioCourseAssessmentRow?>()
        .firstWhere(
          (row) => row!.assessment.scope == AssessmentScope.course,
          orElse: () => null,
        );
    final diplomaId = family?.diplomaAssessment?.id;
    final prepareFamilyHere =
        showStep &&
        family != null &&
        family.isStep &&
        family.diplomaEligible &&
        diplomaId == null;
    final showShareList =
        showStep &&
        family != null &&
        (!family.isLastCourse || widget.area == StudioAssessmentArea.step) &&
        diplomaId != null &&
        payload.familyShare != null &&
        payload.generation?.familyShare != null;

    if (!state.isLoading) _retiredBanks.clear();
    _shownBanks
      ..clear()
      ..addAll([
        for (final row in payload.assessments)
          if (showStep && row.draftVersion != null)
            (assessmentId: row.assessment.id, courseId: null),
        if (showDiplomaPart && payload.familyAssessment?.draftVersion != null)
          (
            assessmentId: payload.familyAssessment!.assessment.id,
            courseId: null,
          ),
        if (showShareList) (assessmentId: diplomaId, courseId: courseId),
      ])
      ..removeWhere((bank) => _retiredBanks.contains(bank.assessmentId));

    if (!_reviewDestinationShown && widget.reviewAssessmentId != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        final target = _reviewDestination.currentContext;
        if (current() && target != null) {
          _reviewDestinationShown = true;
          Scrollable.ensureVisible(target);
        }
      });
    }
    Widget placement(StudioCourseAssessmentRow row) => _PlacementBlock(
      key: row.assessment.id == widget.reviewAssessmentId
          ? _reviewDestination
          : null,
      row: row,
      isEditorContextCurrent: () =>
          current() && _rowCurrent(row, allowUnloaded: true),
      text: text,
      recoveringBank: _bankRecovering(row.assessment.id, null),
      busy:
          _busy ||
          _bankRecovering(row.assessment.id, null) ||
          _retiredBanks.contains(row.assessment.id) ||
          identical(_publicationAwaitingRead[row.assessment.id], row),
      drawOptions: row.assessment.scope == AssessmentScope.family
          ? payload.diplomaDrawOptions
          : null,
      onDraw: (draw) => unawaited(_updateDraw(context, row.assessment, draw)),
      onPublish: () {
        if (current() && _rowCurrent(row)) unawaited(_publish(context, row));
      },
      onDelete: () {
        if (current() && _rowCurrent(row)) unawaited(_delete(context, row));
      },
      onNewVersion: () {
        if (current() && _rowCurrent(row)) unawaited(_newVersion(context, row));
      },
      onBankChanged: () {
        if (current()) _invalidateAll();
      },
      onRetryBank: () => _retryBank(row.assessment.id, null),
      onBankAbsent: () {
        if (current()) _onBankAbsent(row.assessment.id);
      },
      onBankWriteState: (blocked) => current()
          ? _onBankWriteState(
              '${row.assessment.id}:${row.draftVersion?.id}',
              blocked,
            )
          : null,
    );

    Widget preparation() => Column(
      key: const ValueKey('diploma-preparation'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        CredentialDefinitionForms(
          definition: payload.credentialDefinition,
          text: text,
          busy: _busy || familyReviewLocked,
          onSubmit: (request) =>
              unawaited(_putDefinition(context, courseFamilyId, request)),
        ),
        const SizedBox(height: 20),
        if (text.has('assessment.studio.requirements.title')) ...[
          StudioDiplomaRequirementsPanel(
            key: ValueKey<String>('requirements-family-$courseFamilyId'),
            familyId: courseFamilyId,
            bootstrapText: text,
            parentBusy: _busy,
            onCommitted: _invalidateAll,
          ),
          const SizedBox(height: 20),
        ],
      ],
    );

    return Column(
      key: const ValueKey<String>('assessment-window'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          switch (widget.area) {
            StudioAssessmentArea.family
                when text.has('assessment.studio.workspace.family') =>
              text.text('assessment.studio.workspace.family'),
            StudioAssessmentArea.step
                when text.has('assessment.studio.workspace.quiz') =>
              text.text('assessment.studio.workspace.quiz'),
            _ => text.text(StudioAssessmentTextIds.sectionTitle),
          },
          key: const ValueKey<String>('assessment-window-title'),
          style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
        ),
        for (final notice in payload.reviewNotices)
          ListTile(
            key: ValueKey('review-notice-${notice.eventId}'),
            title: Text(notice.presentation.text('message')),
            trailing: TextButton(
              onPressed: () => context.go(notice.target),
              child: Text(text.text('assessment.studio.review_notice.open')),
            ),
          ),
        if (widget.courseTitle case final courseTitle?)
          Text(
            courseTitle,
            key: const ValueKey<String>('assessment-window-course'),
            style: t.bodyMedium,
          ),
        const SizedBox(height: 8),
        Text(
          key: const ValueKey<String>('assessment-bank-status'),
          payload.presentation.text('bank_status'),
          style: t.bodyMedium,
        ),
        const SizedBox(height: 16),
        if (showDiplomaPart && widget.area == StudioAssessmentArea.family)
          preparation(),
        if (showDiplomaPart || prepareFamilyHere) ...[
          if (prepareFamilyHere && !showDiplomaPart)
            if (family.presentation.optional('diploma_first')
                case final String hint)
              Text(hint, style: t.bodyMedium),
          if (showDiplomaPart && payload.familyAssessment != null)
            placement(payload.familyAssessment!)
          else
            _DiplomaCreateBlock(
              text: text,
              family: family,
              options: payload.diplomaDrawOptions,
              choice: _diplomaDrawChoice,
              fallbackDraw: _familyDraw,
              busy: _busy,
              onChoice: (draw) => setState(() => _diplomaDrawChoice = draw),
              onFallbackDraw: (draw) => setState(() => _familyDraw = draw),
              onCreate: (option) async {
                final title = text.text(
                  StudioAssessmentTextIds.placementScopeFamily,
                );
                if (option != null) {
                  final confirmed = await studioConfirm(
                    context,
                    message: option.presentation.text('create_confirm'),
                    confirmLabel: text.text(
                      StudioAssessmentTextIds.placementCreate,
                    ),
                    cancelLabel: text.text(
                      StudioAssessmentTextIds.questionCancel,
                    ),
                    keyPrefix: 'assessment-diploma-create',
                  );
                  if (!confirmed || !context.mounted || !current()) return;
                }
                if (!current()) return;
                await _createFamilyPlacement(
                  context,
                  courseFamilyId: courseFamilyId,
                  title: title,
                  draw: option?.draw ?? _familyDraw,
                );
              },
            ),
          const SizedBox(height: 20),
        ],
        if (showDiplomaPart) ...[
          if (widget.area != StudioAssessmentArea.family) preparation(),
          const ProReviewEntry(),
          if (text.has('practice.teacher.title')) ...[
            StudioPracticePanel(
              key: ValueKey<String>('practice-family-$courseFamilyId'),
              familyId: courseFamilyId,
              bootstrapText: text,
            ),
            const SizedBox(height: 20),
          ],
          CredentialResultsSection(courseFamilyId: courseFamilyId, text: text),
          const SizedBox(height: 20),
        ],
        if (showStep) ...[
          if (widget.area == StudioAssessmentArea.combined)
            if (family?.presentation.optional('home_hint')
                case final String hint)
              Text(
                hint,
                key: const ValueKey<String>('assessment-home-hint'),
                style: t.bodyMedium,
              ),
          if (ineligibleOnStep != null)
            Text(
              ineligibleOnStep,
              key: const ValueKey<String>('assessment-diploma-ineligible'),
              style: t.bodyMedium,
            ),
          if (family != null && family.isStep && courseSubtest == null) ...[
            const SizedBox(height: 12),
            _StepBlock(
              family: family,
              text: text,
              busy: _busy,
              showPreparationHint: !prepareFamilyHere,
              onCreate: () async {
                final confirmation = family.createConfirm;
                if (confirmation == null) return;
                final confirmed = await studioConfirm(
                  context,
                  message: confirmation,
                  confirmLabel: text.text(
                    StudioAssessmentTextIds.placementCreate,
                  ),
                  cancelLabel: text.text(
                    StudioAssessmentTextIds.questionCancel,
                  ),
                  keyPrefix: 'assessment-step',
                );
                if (!confirmed || !context.mounted || !current()) return;
                await _requestStep(context);
              },
            ),
          ],
          for (final row in payload.assessments) ...[
            const SizedBox(height: 16),
            placement(row),
          ],
          if (payload.familyShare?.presentation.optional('share')
              case final String share) ...[
            const SizedBox(height: 16),
            Text(
              share,
              key: const ValueKey<String>('assessment-family-share'),
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
            ),
          ],
          if (showShareList)
            _FilteredDiplomaReview(
              isEditorContextCurrent: current,
              assessmentId: diplomaId,
              courseId: courseId,
              text: text,
              busy: _busy || _bankRecovering(diplomaId, courseId),
              onRetry: () => _retryBank(diplomaId, courseId),
              onChanged: () {
                if (current()) _invalidateAll();
              },
              onAbsent: () {
                if (current()) _onBankAbsent(diplomaId);
              },
              onWriteState: (blocked) {
                if (current()) _onBankWriteState(diplomaId, blocked);
              },
            ),
          const SizedBox(height: 16),
          FilledButton.icon(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-generate'),
            onPressed: canGenerate
                ? () => unawaited(_requestRun(context))
                : null,
            icon: const Icon(Icons.auto_awesome_outlined),
            label: Text(
              generation?.presentation.optional('cta') ??
                  text.text(StudioAssessmentTextIds.generateCta),
            ),
          ),
          if (blocked != null)
            Text(
              blocked,
              key: const ValueKey<String>('assessment-generate-blocked'),
              style: t.bodySmall,
            ),
        ],
        if (shownRun != null) ...[
          const SizedBox(height: 8),
          _RunStatus(run: shownRun),
        ],
        if (runId != null && (polled == null || runState!.hasError))
          StudioAsyncState(
            retryRefusals: true,
            text: text,
            loading: runState?.isLoading ?? true,
            error: runState?.error,
            onRetry: _retryWindow,
          ),
      ],
    );
  }
}

class _StepBlock extends StatelessWidget {
  const _StepBlock({
    required this.family,
    required this.text,
    required this.busy,
    required this.onCreate,
    this.showPreparationHint = true,
  });

  final bool showPreparationHint;

  final StudioFamilyFacts family;
  final SurfaceTextBundle text;
  final bool busy;
  final Future<void> Function() onCreate;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final label = text.textOrNull(
      StudioAssessmentTextIds.stepCreateAndGenerate,
    );
    return Column(
      key: const ValueKey<String>('assessment-step'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (showPreparationHint)
          if (family.presentation.optional('diploma_first')
              case final String diplomaFirst)
            Text(
              diplomaFirst,
              key: const ValueKey<String>('assessment-step-diploma-first'),
              style: t.bodyMedium,
            ),
        if (label != null) ...[
          const SizedBox(height: 8),
          FilledButton.icon(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-step-create'),
            onPressed: busy || family.createConfirm == null
                ? null
                : () => unawaited(onCreate()),
            icon: const Icon(Icons.add_task_outlined),
            label: Text(label),
          ),
        ],
      ],
    );
  }
}

class _DiplomaCreateBlock extends StatelessWidget {
  const _DiplomaCreateBlock({
    required this.text,
    required this.family,
    required this.options,
    required this.choice,
    required this.fallbackDraw,
    required this.busy,
    required this.onChoice,
    required this.onFallbackDraw,
    required this.onCreate,
  });

  final SurfaceTextBundle text;
  final StudioFamilyFacts? family;
  final List<StudioDiplomaDrawOption>? options;
  final int? choice;
  final int fallbackDraw;
  final bool busy;
  final ValueChanged<int> onChoice;
  final ValueChanged<int> onFallbackDraw;
  final Future<void> Function(StudioDiplomaDrawOption? option) onCreate;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final family = this.family;
    if (family != null && !family.diplomaEligible) {
      final ineligible = family.presentation.optional('ineligible');
      return Column(
        key: const ValueKey<String>('assessment-new-family-placement'),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (ineligible != null)
            Text(
              ineligible,
              key: const ValueKey<String>('assessment-diploma-ineligible'),
              style: t.bodyMedium,
            ),
        ],
      );
    }
    final options = this.options;
    final StudioDiplomaDrawOption? selected = options == null
        ? null
        : options.cast<StudioDiplomaDrawOption?>().firstWhere(
                (option) => option!.draw == choice,
                orElse: () => null,
              ) ??
              options.cast<StudioDiplomaDrawOption?>().firstWhere(
                (option) => option!.isDefault,
                orElse: () => options.isEmpty ? null : options.first,
              );
    return Column(
      key: const ValueKey<String>('assessment-new-family-placement'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            const Icon(Icons.workspace_premium_outlined, size: 20),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                text.text(StudioAssessmentTextIds.placementScopeFamily),
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
            ),
          ],
        ),
        Text(
          text.text(StudioAssessmentTextIds.placementDrawLabel),
          style: t.bodySmall,
        ),
        if (options != null)
          DropdownButton<int>(
            key: const ValueKey<String>('assessment-diploma-draw'),
            value: selected?.draw,
            onChanged: busy
                ? null
                : (draw) => draw == null ? null : onChoice(draw),
            items: [
              for (final option in options)
                DropdownMenuItem<int>(
                  value: option.draw,
                  child: Text(option.presentation.text('label')),
                ),
            ],
          )
        else
          _DrawSizeField(
            key: const ValueKey<String>('assessment-diploma-draw'),
            text: text,
            value: fallbackDraw,
            min: 20,
            max: 25,
            enabled: !busy,
            onChanged: onFallbackDraw,
          ),
        FilledButton.icon(
          style: assessmentFilledButtonStyle(),
          key: const ValueKey<String>('assessment-new-family-placement-create'),
          onPressed: busy || (options != null && selected == null)
              ? null
              : () => unawaited(onCreate(selected)),
          icon: const Icon(Icons.save_outlined),
          label: Text(text.text(StudioAssessmentTextIds.placementCreate)),
        ),
      ],
    );
  }
}

class _FilteredDiplomaReview extends ConsumerWidget {
  const _FilteredDiplomaReview({
    required this.assessmentId,
    required this.courseId,
    required this.text,
    required this.isEditorContextCurrent,
    required this.busy,
    required this.onChanged,
    required this.onAbsent,
    required this.onWriteState,
    required this.onRetry,
  });

  final String assessmentId;
  final String courseId;
  final SurfaceTextBundle text;
  final bool Function() isEditorContextCurrent;
  final bool busy;
  final VoidCallback onChanged;
  final VoidCallback onRetry;
  final VoidCallback onAbsent;
  final ValueChanged<bool> onWriteState;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final key = (assessmentId: assessmentId, courseId: courseId);
    final bankState = ref.watch(studioCourseDraftBankProvider(key));
    final bank = bankState.valueOrNull;
    if (bank == null || bankState.error is StudioAssessmentRefusal) {
      if (bankState.error case final StudioAssessmentRefusal refusal
          when refusal.code == StudioAssessmentRefusalCodes.noDraft) {
        return _AbsentDraft(
          key: ValueKey<String>('assessment-share-review-absent'),
          onAbsent: onAbsent,
        );
      }
      return StudioAsyncState(
        retryRefusals: true,
        text: text,
        loading: bankState.isLoading,
        error: bankState.error,
        onRetry: onRetry,
      );
    }
    return StudioDraftBankReview(
      key: const ValueKey<String>('assessment-share-review'),
      assessmentId: assessmentId,
      isEditorContextCurrent: isEditorContextCurrent,
      courseId: courseId,
      isFamily: true,
      bank: bank,
      text: text,
      busy: busy || bankState.isLoading,
      onWriteState: onWriteState,
      onChanged: onChanged,
    );
  }
}

class _AbsentDraft extends StatefulWidget {
  const _AbsentDraft({super.key, required this.onAbsent});
  final VoidCallback onAbsent;

  @override
  State<_AbsentDraft> createState() => _AbsentDraftState();
}

class _AbsentDraftState extends State<_AbsentDraft> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.onAbsent();
    });
  }

  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}

class _RunStatus extends StatelessWidget {
  const _RunStatus({required this.run});

  final StudioGenerationRun run;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Column(
      key: ValueKey<String>('assessment-run-${run.status.wire}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (!run.status.isTerminal)
          const SizedBox(
            width: 16,
            height: 16,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
        Text(
          run.presentation.text('status'),
          key: const ValueKey<String>('assessment-run-status'),
          style: t.bodySmall,
        ),
        if (run.presentation.optional('progress') case final String progress)
          Text(
            progress,
            key: const ValueKey<String>('assessment-run-progress'),
            style: t.bodySmall,
          ),
        if (run.presentation.optional('reused') case final String reused)
          Text(reused, style: t.bodySmall),
        if (run.presentation.optional('rephrase_rejected') case final rejected?)
          Text(
            rejected,
            key: const ValueKey('assessment-run-rephrase-rejected'),
            style: t.bodySmall,
          ),
        if (run.presentation.optional('skipped') case final String skipped)
          Text(
            skipped,
            key: const ValueKey<String>('assessment-run-skipped'),
            style: t.bodySmall,
          ),
        if (run.hasNoTextLessons) ...[
          if (run.presentation.optional('no_text') case final String message)
            Text(
              message,
              key: const ValueKey<String>('assessment-run-no-text'),
              style: t.bodySmall,
            ),
          for (final lesson in run.noTextLessons)
            if (lesson.lessonTitle case final String title)
              Text(
                title,
                key: ValueKey<String>('assessment-no-text-${lesson.lessonId}'),
                style: t.bodySmall,
              ),
        ],
      ],
    );
  }
}

class _PlacementBlock extends ConsumerWidget {
  const _PlacementBlock({
    super.key,
    required this.row,
    required this.text,
    required this.isEditorContextCurrent,
    required this.busy,
    required this.recoveringBank,
    this.drawOptions,
    required this.onDraw,
    required this.onPublish,
    required this.onDelete,
    required this.onNewVersion,
    required this.onBankChanged,
    required this.onRetryBank,
    required this.onBankAbsent,
    required this.onBankWriteState,
  });

  final StudioCourseAssessmentRow row;
  final SurfaceTextBundle text;
  final bool Function() isEditorContextCurrent;
  final bool busy;
  final bool recoveringBank;

  final List<StudioDiplomaDrawOption>? drawOptions;
  final ValueChanged<int> onDraw;
  final VoidCallback onPublish;
  final VoidCallback onDelete;
  final VoidCallback onNewVersion;
  final VoidCallback onBankChanged;
  final VoidCallback onRetryBank;
  final VoidCallback onBankAbsent;
  final ValueChanged<bool> onBankWriteState;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final assessment = row.assessment;
    final isFamily = assessment.scope == AssessmentScope.family;
    final bankState = row.draftVersion == null
        ? null
        : ref.watch(studioDraftBankProvider(assessment.id));
    final busy = this.busy || (bankState?.isLoading ?? false);
    final noDraft =
        bankState?.error is StudioAssessmentRefusal &&
        (bankState!.error as StudioAssessmentRefusal).code ==
            StudioAssessmentRefusalCodes.noDraft;
    final receivedBank = bankState?.error is StudioAssessmentRefusal
        ? null
        : bankState?.valueOrNull;
    final staleBank =
        receivedBank != null && receivedBank.version.id != row.draftVersion?.id;
    final bank = staleBank ? null : receivedBank;
    final review = bank?.review ?? row.review;
    final reviewLocked = review?.editable == false;
    final drawLocked =
        reviewLocked ||
        (row.drawLocked?.locked ?? row.publishedVersion != null);
    final lockedText = row.drawLocked?.reason == null
        ? null
        : text.textOrNull(row.drawLocked!.reason!.textId);
    final deleteLabel = row.canOfferDelete
        ? text.textOrNull(StudioAssessmentTextIds.placementDelete)
        : null;
    final newVersionLabel = row.canOfferNewVersion
        ? text.textOrNull(StudioAssessmentTextIds.versionNew)
        : null;
    final drawLabels = drawOptions == null
        ? null
        : <int, String>{
            for (final option in drawOptions!)
              option.draw: option.presentation.text('label'),
          };
    return Column(
      key: ValueKey<String>('assessment-placement-${assessment.id}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(
              isFamily ? Icons.workspace_premium_outlined : Icons.quiz_outlined,
              size: 20,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                row.presentation.text('title'),
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
            ),
            _DrawSizeField(
              text: text,
              display: row.presentation.text('draw'),
              labels: drawLabels,
              locked: drawLocked,
              key: ValueKey<String>('assessment-draw-${assessment.id}'),
              value: assessment.servedQuestionCount,
              min: isFamily ? 20 : 5,
              max: isFamily ? 25 : 5,
              enabled: !busy && !drawLocked,
              onChanged: onDraw,
            ),
          ],
        ),
        if (row.isDrawLocked && lockedText != null)
          Text(
            lockedText,
            key: ValueKey<String>('assessment-draw-locked-${assessment.id}'),
            style: t.bodySmall,
          ),
        if (row.presentation.optional('operator_approval')
            case final String approval)
          Text(
            approval,
            key: ValueKey<String>(
              'assessment-operator-approval-${assessment.id}',
            ),
            style: t.bodySmall,
          ),
        if (deleteLabel != null || newVersionLabel != null)
          Wrap(
            spacing: 4,
            children: [
              if (deleteLabel != null)
                TextButton.icon(
                  key: ValueKey<String>('assessment-delete-${assessment.id}'),
                  onPressed: busy || reviewLocked
                      ? null
                      : () => unawaited(
                          _confirmThen(
                            context,
                            message: row.deleteConfirm!,
                            confirmLabel: deleteLabel,
                            keyPrefix: 'assessment-delete-${assessment.id}',
                            then: onDelete,
                          ),
                        ),
                  icon: const Icon(Icons.delete_outline, size: 18),
                  label: Text(deleteLabel),
                ),
              if (newVersionLabel != null)
                TextButton.icon(
                  key: ValueKey<String>(
                    'assessment-new-version-${assessment.id}',
                  ),
                  onPressed: busy || reviewLocked
                      ? null
                      : () => unawaited(
                          _confirmThen(
                            context,
                            message: row.newVersionConfirm!,
                            confirmLabel: newVersionLabel,
                            keyPrefix:
                                'assessment-new-version-${assessment.id}',
                            then: onNewVersion,
                          ),
                        ),
                  icon: const Icon(Icons.content_copy_outlined, size: 18),
                  label: Text(newVersionLabel),
                ),
            ],
          ),
        if (isFamily && review != null)
          StudioAssessmentReviewPanel(
            assessmentId: assessment.id,
            review: review,
            text: text,
            busy: busy,
            refusals: bank?.reviewRefusals ?? row.reviewRefusals,
            onBusy: onBankWriteState,
            onRefresh: () {
              ref.invalidate(studioDraftBankProvider(assessment.id));
              onBankChanged();
            },
          ),
        if (bank != null) ...[
          const SizedBox(height: 8),
          StudioDraftBankReview(
            key: ValueKey('${assessment.id}-${bank.version.id}'),
            assessmentId: assessment.id,
            isEditorContextCurrent: isEditorContextCurrent,
            isFamily: isFamily,
            bank: bank,
            text: text,
            busy: busy || reviewLocked,
            onWriteState: onBankWriteState,
            onChanged: onBankChanged,
          ),
        ],
        if (noDraft)
          _AbsentDraft(onAbsent: onBankAbsent)
        else if (staleBank && !recoveringBank)
          _AbsentDraft(
            key: ValueKey('refresh-draft-${row.draftVersion?.id}'),
            onAbsent: () =>
                ref.invalidate(studioDraftBankProvider(assessment.id)),
          ),
        if (!noDraft &&
            bankState != null &&
            (bank == null || bankState.hasError))
          StudioAsyncState(
            retryRefusals: true,
            text: text,
            loading: bankState.isLoading,
            error: bankState.error,
            onRetry: onRetryBank,
          ),
        const SizedBox(height: 8),
        _PublishBlock(
          row: row,
          text: text,
          busy: busy || noDraft || staleBank,
          onPublish: onPublish,
        ),
      ],
    );
  }

  Future<void> _confirmThen(
    BuildContext context, {
    required String message,
    required String confirmLabel,
    required String keyPrefix,
    required VoidCallback then,
  }) async {
    final confirmed = await studioConfirm(
      context,
      message: message,
      confirmLabel: confirmLabel,
      cancelLabel: text.text(StudioAssessmentTextIds.questionCancel),
      keyPrefix: keyPrefix,
    );
    if (confirmed) then();
  }
}

class _DrawSizeField extends StatelessWidget {
  const _DrawSizeField({
    super.key,
    required this.text,
    this.display,
    this.labels,
    this.locked = false,
    required this.value,
    required this.min,
    required this.max,
    required this.enabled,
    required this.onChanged,
  });

  final int value;
  final SurfaceTextBundle text;
  final String? display;

  final Map<int, String>? labels;

  final bool locked;
  final int min;
  final int max;
  final bool enabled;
  final ValueChanged<int> onChanged;

  @override
  Widget build(BuildContext context) {
    final label = text.text(StudioAssessmentTextIds.placementDrawLabel);
    if (min == max || (locked && display != null)) {
      return Semantics(
        label: label,
        child: Text(
          display ?? '$value',
          style: Theme.of(context).textTheme.labelLarge,
        ),
      );
    }
    return Semantics(
      label: label,
      child: DropdownButton<int>(
        value: value.clamp(min, max),
        onChanged: enabled
            ? (next) => next == null ? null : onChanged(next)
            : null,
        items: [
          for (var n = min; n <= max; n++)
            DropdownMenuItem<int>(value: n, child: Text(labels?[n] ?? '$n')),
        ],
      ),
    );
  }
}

class _PublishBlock extends StatelessWidget {
  const _PublishBlock({
    required this.row,
    required this.text,
    required this.busy,
    required this.onPublish,
  });

  final StudioCourseAssessmentRow row;
  final SurfaceTextBundle text;
  final bool busy;
  final VoidCallback onPublish;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final refusals = row.publicationRefusalDetails;
    return Column(
      key: ValueKey<String>('assessment-publish-${row.assessment.id}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (row.presentation.optional('publish_title') case final String title)
          Text(
            title,
            style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
          ),
        if (row.presentation.optional('publish_body') case final String body)
          Text(body, style: t.bodySmall),
        for (final (index, refusal) in refusals.indexed)
          Text(
            refusal.message,
            key: ValueKey<String>(
              'assessment-refusal-${row.assessment.id}-${refusal.code}-$index',
            ),
            style: t.bodySmall,
          ),
        const SizedBox(height: 4),
        FilledButton(
          style: assessmentFilledButtonStyle(),
          key: ValueKey<String>('assessment-publish-cta-${row.assessment.id}'),
          onPressed: busy || row.draftVersion == null || !row.isPublishable
              ? null
              : onPublish,
          child: Text(text.text(StudioAssessmentTextIds.publishCta)),
        ),
      ],
    );
  }
}
