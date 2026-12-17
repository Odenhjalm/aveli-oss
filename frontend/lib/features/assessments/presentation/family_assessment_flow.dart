part of 'assessment_page.dart';

enum _FamilyRequest { read, start, submit, cancel, course }

class _FamilyAssessmentFlow extends ConsumerStatefulWidget {
  const _FamilyAssessmentFlow({
    super.key,
    this.initialContext,
    this.attemptId,
    this.navigation,
  });
  final AssessmentContext? initialContext;
  final String? attemptId;
  final _AssessmentNavigation? navigation;

  @override
  ConsumerState<_FamilyAssessmentFlow> createState() =>
      _FamilyAssessmentFlowState();
}

class _FamilyAssessmentFlowState extends ConsumerState<_FamilyAssessmentFlow> {
  AssessmentContext? _contextData;
  FamilyAttemptOverview? _overview;
  FamilyAttemptLifecycle? _lifecycle;
  FamilyAttemptStartCommand? _startCommand;
  String? _cancelCommandId;
  String? _readTargetId;
  _FamilyRequest? _request;
  AssessmentRefusal? _refusal;
  EvidenceRecovery? _evidenceRecovery;
  String? _recoveryAttemptId;
  String? _recoveryCommandId;
  String? _errorId;
  bool _mustRead = false;
  bool _startUnknown = false;
  bool _conductCommandRefused = false;
  bool _accepted = false;
  bool _showIntro = false;
  bool _courseFailed = false;
  bool _didLeave = false;
  int _epoch = 0;
  int _index = 0;
  final Map<String, List<int>> _answers = {};
  Object? _owner;
  DialogRoute<bool>? _dialog;
  final _leaveButtonFocus = FocusNode();
  late final Future<void> Function() _leaveHandler = _requestLeave;

  bool get _busy => _request != null;
  bool get _locked => _busy || _mustRead;
  AssessmentCourseTarget? get _courseTarget => _lifecycle != null
      ? _lifecycle!.courseTarget
      : _overview != null
      ? _overview!.courseTarget
      : _contextData?.courseTarget;
  AssessmentsRepository get _repository =>
      ref.read(assessmentsRepositoryProvider);
  SurfaceTextBundle? get _text =>
      _lifecycle?.text ?? _contextData?.text ?? _overview?.text;
  String? get _familyId =>
      _lifecycle?.courseFamilyId ??
      _contextData?.courseFamilyId ??
      _overview?.courseFamilyId;

  @override
  void initState() {
    super.initState();
    _owner = ref.read(authSessionScopeProvider).cacheKey;
    _contextData = widget.initialContext;
    _overview = _contextData?.diploma?.attemptState;
    _showIntro = _overview?.nextAction == FamilyAttemptAction.start;
    widget.navigation?.onLeave = _leaveHandler;
    if (widget.attemptId != null || _overview == null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_refresh());
      });
    }
  }

  @override
  void dispose() {
    _epoch += 1;
    _leaveButtonFocus.dispose();
    if (identical(widget.navigation?.onLeave, _leaveHandler)) {
      widget.navigation?.onLeave = null;
    }
    final dialog = _dialog;
    if (dialog?.isActive == true) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (dialog!.isActive) dialog.navigator?.removeRoute(dialog);
      });
    }
    super.dispose();
  }

  bool _live(int epoch) {
    if (!mounted ||
        _didLeave ||
        epoch != _epoch ||
        ref.read(authSessionScopeProvider).cacheKey != _owner) {
      return false;
    }
    final route = ModalRoute.of(context);
    return route == null || route.isCurrent || _dialog?.isCurrent == true;
  }

  Future<void> _openDiplomaAction(DiplomaAction action) async {
    if (_locked) return;
    if (const {
          'open_restart',
          'continue_qualification_round',
        }.contains(action.kind) &&
        action.target['course_family_id'] == _familyId) {
      final epoch = _epoch;
      await context.push(
        RoutePath.ownDiplomaWithFamily(
          _familyId!,
          revokedCredentialId: action.target['revoked_credential_id'],
        ),
      );
      if (_live(epoch)) await _refresh();
      return;
    }
    if (action.kind != 'view_requirements') return;
    final target = action.target;
    final family = target['course_family_id'];
    final round = target['qualification_round_ref'];
    final version = target['requirements_version_ref'];
    if (family != _familyId || round == null || version == null) return;
    final epoch = _epoch;
    await context.push(
      RoutePath.diplomaRequirementsWithFamily(
        family!,
        roundRef: round,
        requirementsVersionRef: version,
      ),
    );
    if (_live(epoch)) await _refresh();
  }

  void _begin(_FamilyRequest kind) {
    setState(() {
      _request = kind;
      _refusal = null;
      _evidenceRecovery = null;
      _errorId = null;
      _courseFailed = false;
    });
  }

  void _end(int epoch) {
    if (!mounted ||
        epoch != _epoch ||
        _didLeave ||
        ref.read(authSessionScopeProvider).cacheKey != _owner) {
      return;
    }
    final live = _live(epoch);
    setState(() {
      _request = null;
      if (!live) _mustRead = true;
    });
  }

  bool _sameDraw(FamilyAttemptLifecycle before, FamilyAttemptLifecycle after) {
    if (before.version != after.version ||
        before.questions.length != after.questions.length) {
      return false;
    }
    for (var n = 0; n < before.questions.length; n++) {
      final a = before.questions[n];
      final b = after.questions[n];
      if (a.id != b.id ||
          a.n != b.n ||
          a.kind != b.kind ||
          a.prompt != b.prompt ||
          !listEquals(a.options, b.options)) {
        return false;
      }
    }
    return true;
  }

  void _apply(FamilyAttemptLifecycle value) {
    final previous = _lifecycle;
    if (_familyId != null &&
        !assessmentIdentityMatches(value.courseFamilyId, _familyId)) {
      throw StateError('Lifecycle family changed');
    }
    if (value.isOpen &&
        (value.questions.isEmpty ||
            value.questions.length != value.attempt.questionCount)) {
      throw StateError('Open attempt lacks its pinned draw');
    }
    final same = assessmentIdentityMatches(
      previous?.attempt.id,
      value.attempt.id,
    );
    if (same &&
        previous!.isOpen &&
        value.isOpen &&
        !_sameDraw(previous, value)) {
      throw StateError('Pinned draw changed during recovery');
    }
    setState(() {
      _lifecycle = value;
      _readTargetId = null;
      if (!same) {
        _answers.clear();
        _index = 0;
        _cancelCommandId = null;
      }
      _overview = null;
      _mustRead = false;
      _startUnknown = false;
      _startCommand = null;
      _conductCommandRefused = false;
      _refusal = null;
      _errorId = null;
      _showIntro = false;
      _accepted = false;
    });
    if (!value.isOpen) refreshLearnerAssessmentGates(ref);
  }

  Future<void> _readAttempt(String id) async {
    if (_busy) return;
    final epoch = _epoch;
    _readTargetId = id;
    _begin(_FamilyRequest.read);
    try {
      final value = await _repository.fetchFamilyAttempt(id);
      if (!_live(epoch)) return;
      if (!assessmentIdentityMatches(value.attempt.id, id)) {
        throw StateError('Attempt identity changed');
      }
      _apply(value);
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        if (_isEvidenceRecovery(error)) {
          await _loadEvidenceRecovery(id, error, epoch);
        } else {
          setState(() {
            _refusal = error;
            _mustRead = true;
          });
        }
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.result.load_failed';
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  static bool _isEvidenceRecovery(AssessmentRefusal error) =>
      error.code == 'qualification_evidence_unavailable' &&
      error.detail['read_state'] == 'recovery';

  static EvidenceRecovery? _embeddedRecovery(AssessmentRefusal error) {
    try {
      return EvidenceRecovery.fromResponse(error.detail['recovery']);
    } catch (_) {
      return null;
    }
  }

  Future<void> _loadEvidenceRecovery(
    String id,
    AssessmentRefusal refusal,
    int epoch,
  ) async {
    EvidenceRecovery? value;
    final target = _embeddedRecovery(refusal)?.targetAttemptId ?? id;
    try {
      value = await _repository.fetchQualificationRecovery(target);
    } on AssessmentRefusal catch (read) {
      if (_live(epoch)) {
        setState(() {
          _refusal = read;
          _mustRead = true;
        });
      }
      return;
    } catch (_) {
      value = _embeddedRecovery(refusal);
    }
    if (!_live(epoch)) return;
    final case_ = value;
    setState(() {
      if (case_ == null) {
        _errorId = 'assessment.learner.result.load_failed';
      } else {
        _showEvidenceRecovery(case_);
        _refusal = null;
      }
      _mustRead = true;
    });
  }

  void _showEvidenceRecovery(EvidenceRecovery value) {
    if (_recoveryAttemptId != value.targetAttemptId) _recoveryCommandId = null;
    _recoveryAttemptId = value.targetAttemptId;
    _evidenceRecovery = value;
  }

  Future<void> _actOnEvidenceRecovery() async {
    if (_busy) return;
    final epoch = _epoch;
    final recovery = _evidenceRecovery;
    final id = _recoveryAttemptId;
    if (recovery == null || id == null) return;
    setState(() {
      _request = _FamilyRequest.read;
      _errorId = null;
    });
    try {
      final value = recovery.recorded
          ? await _repository.fetchQualificationRecovery(id)
          : await _repository.requestQualificationRecovery(
              id,
              commandId: _recoveryCommandId ??= const Uuid().v4(),
            );
      if (!_live(epoch)) return;
      setState(() {
        _showEvidenceRecovery(value);
        _refusal = null;
        _mustRead = true;
        if (value.recorded) _recoveryCommandId = null;
      });
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        setState(() {
          _refusal = error;
          _evidenceRecovery = null;
          _recoveryCommandId = null; // the command was answered
          _mustRead = true;
        });
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.result.load_failed';
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  Future<void> _refresh() async {
    if (_busy) return;
    if (ref.read(assessmentPresentationTextsProvider).hasError) {
      ref.invalidate(assessmentPresentationTextsProvider);
    }
    final id = _readTargetId ?? _lifecycle?.attempt.id ?? widget.attemptId;
    if (id != null && !_showIntro) return _readAttempt(id);
    final epoch = _epoch;
    _begin(_FamilyRequest.read);
    try {
      final family = _familyId;
      var overview = family == null
          ? null
          : await _repository.fetchFamilyAttemptState(family);
      if (!_live(epoch)) return;
      AssessmentContext? nextContext;
      if (overview == null ||
          overview.nextAction == FamilyAttemptAction.start) {
        final assessmentId =
            overview?.actionTarget?.assessmentId ??
            _contextData?.assessmentId ??
            widget.initialContext?.assessmentId;
        if (assessmentId == null) {
          throw StateError('Missing current start target');
        }
        nextContext = await _repository.fetchContext(assessmentId);
        if (!_live(epoch)) return;
        if (!nextContext.isDiploma ||
            (family != null &&
                !assessmentIdentityMatches(
                  nextContext.courseFamilyId,
                  family,
                ))) {
          throw StateError('Context family changed');
        }
        overview = nextContext.diploma?.attemptState ?? overview;
        if (overview == null) {
          overview = await _repository.fetchFamilyAttemptState(
            nextContext.courseFamilyId,
          );
          if (!_live(epoch)) return;
        }
      }
      setState(() {
        _overview = overview;
        if (nextContext != null) _contextData = nextContext;
        _mustRead = false;
        _accepted = false;
        _showIntro = overview?.nextAction == FamilyAttemptAction.start;
        if (_conductCommandRefused &&
            overview?.openAttempt == null &&
            overview?.nextAction == FamilyAttemptAction.start) {
          _startCommand = null;
          _startUnknown = false;
          _conductCommandRefused = false;
        }
      });
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        setState(() {
          _refusal = error;
          _mustRead = true;
        });
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.load_failed';
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  Future<void> _start({bool retry = false}) async {
    if (_busy || _mustRead) return;
    final data = _contextData;
    if (data == null ||
        (!retry &&
            (!_accepted ||
                _overview?.nextAction != FamilyAttemptAction.start))) {
      return;
    }
    final version = data.diploma?.conductTextVersion;
    if (!retry && version == null) return;
    if (!retry) {
      _startCommand = FamilyAttemptStartCommand(
        commandId: const Uuid().v4(),
        assessmentId: data.assessmentId,
        conductTextVersion: version!,
      );
    }
    final command = _startCommand;
    if (command == null) return;
    final epoch = _epoch;
    _begin(_FamilyRequest.start);
    try {
      final value = await _repository.startFamilyAttempt(command);
      if (!_live(epoch)) return;
      _apply(value);
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        setState(() {
          _refusal = error;
          _mustRead = true;
          if (error.code == 'conduct_text_version_unknown') {
            _conductCommandRefused = true;
          }
        });
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.start_failed';
          _startUnknown = true;
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  Future<void> _submit() async {
    final attempt = _lifecycle;
    if (_locked || attempt?.isOpen != true) return;
    final epoch = _epoch;
    final answers = {
      for (final entry in _answers.entries)
        entry.key: List<int>.of(entry.value),
    };
    _begin(_FamilyRequest.submit);
    try {
      final value = await _repository.submitFamilyAttempt(
        attempt!.attempt.id,
        answers: answers,
      );
      if (!_live(epoch)) return;
      _apply(value);
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        setState(() {
          _refusal = error;
          _mustRead = error.code != 'answers_invalid';
        });
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.submit_failed';
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  Future<bool?> _ask({
    required String title,
    required String body,
    required String keep,
    required String confirm,
    required String prefix,
  }) async {
    if (_dialog != null) return null;
    var completed = false;
    late final DialogRoute<bool> route;
    void complete(bool value) {
      if (completed || !route.isCurrent) return;
      completed = true;
      route.navigator?.pop(value);
    }

    route = DialogRoute<bool>(
      context: context,
      builder: (context) => AlertDialog(
        key: ValueKey('$prefix-dialog'),
        title: Text(title),
        content: Text(body),
        actions: [
          TextButton(
            key: ValueKey('$prefix-stay'),
            onPressed: () => complete(false),
            child: Text(keep),
          ),
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: ValueKey('$prefix-confirm'),
            onPressed: () => complete(true),
            child: Text(confirm),
          ),
        ],
      ),
    );
    _dialog = route;
    try {
      return await Navigator.of(context).push(route);
    } finally {
      if (identical(_dialog, route)) _dialog = null;
    }
  }

  Future<void> _requestLeave({bool fromButton = false}) async {
    if (_didLeave || _dialog != null) return;
    final route = ModalRoute.of(context);
    if (route != null && !route.isCurrent) return;
    final epoch = _epoch;
    final confirmedOpen =
        _lifecycle?.isOpen == true || _overview?.openAttempt?.isOpen == true;
    if (confirmedOpen) {
      final text = _text;
      const required = [
        'assessment.learner.attempt.leave_confirm.title',
        'assessment.learner.attempt.leave_confirm.body',
        'assessment.learner.attempt.leave_confirm.stay',
        'assessment.learner.attempt.leave',
      ];
      if (text == null || !required.every(text.has)) {
        setState(() {
          _errorId = 'assessment.learner.load_failed';
          _mustRead = true;
        });
        return;
      }
      final leave = await _ask(
        title: text.text(required[0]),
        body: text.text(required[1]),
        keep: text.text(required[2]),
        confirm: text.text(required[3]),
        prefix: 'family-leave',
      );
      if (!_live(epoch)) return;
      if (leave != true) {
        if (fromButton) {
          _leaveButtonFocus.requestFocus();
        } else {
          widget.navigation?.focusBack?.call();
        }
        return;
      }
    }
    if (!mounted || !_live(epoch)) return;
    _didLeave = true;
    _epoch += 1;
    _leaveAssessment(context);
  }

  Future<void> _confirmCancel() async {
    final attempt = _lifecycle;
    if (_locked || attempt?.isOpen != true || _dialog != null) return;
    final epoch = _epoch;
    final text = attempt!.text;
    const fields = [
      'assessment.learner.attempt.cancel.title',
      'assessment.learner.attempt.cancel.keep',
      'assessment.learner.attempt.cancel.confirm',
    ];
    final body = attempt.presentation.optional('cancel_body');
    if (body == null || !fields.every(text.has)) {
      setState(() {
        _errorId = 'assessment.learner.load_failed';
        _mustRead = true;
      });
      return;
    }
    final confirmed = await _ask(
      title: text.text(fields[0]),
      body: body,
      keep: text.text(fields[1]),
      confirm: text.text(fields[2]),
      prefix: 'family-cancel',
    );
    if (!_live(epoch) ||
        confirmed != true ||
        _lifecycle?.isOpen != true ||
        !assessmentIdentityMatches(
          _lifecycle?.attempt.id,
          attempt.attempt.id,
        ) ||
        _locked) {
      return;
    }
    _cancelCommandId ??= const Uuid().v4();
    _begin(_FamilyRequest.cancel);
    try {
      final value = await _repository.cancelFamilyAttempt(
        attempt.attempt.id,
        commandId: _cancelCommandId!,
      );
      if (!_live(epoch)) return;
      _apply(value);
    } on AssessmentRefusal catch (error) {
      if (_live(epoch)) {
        setState(() {
          _refusal = error;
          _mustRead = true;
        });
      }
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _errorId = 'assessment.learner.attempt.cancel_failed';
          _mustRead = true;
        });
      }
    } finally {
      _end(epoch);
    }
  }

  Future<void> _next(
    FamilyAttemptAction action,
    FamilyAttemptActionTarget? target,
  ) async {
    if (_busy || _mustRead) return;
    if (action == FamilyAttemptAction.resume) {
      final id = target?.attemptId;
      if (id != null) await _readAttempt(id);
    } else if (action == FamilyAttemptAction.start) {
      final id = target?.assessmentId;
      if (id == null) return;
      final epoch = _epoch;
      _begin(_FamilyRequest.read);
      try {
        final value = await _repository.fetchContext(id);
        if (!_live(epoch)) return;
        if (!value.isDiploma ||
            !assessmentIdentityMatches(value.courseFamilyId, _familyId) ||
            !assessmentIdentityMatches(value.assessmentId, id)) {
          throw StateError('Start target changed');
        }
        final overview =
            value.diploma?.attemptState ??
            await _repository.fetchFamilyAttemptState(value.courseFamilyId);
        if (!_live(epoch)) return;
        setState(() {
          _contextData = value;
          _overview = overview;
          _lifecycle = null;
          _accepted = false;
          _answers.clear();
          _index = 0;
          _startCommand = null;
          _cancelCommandId = null;
          _startUnknown = false;
          _showIntro = overview.nextAction == FamilyAttemptAction.start;
        });
      } on AssessmentRefusal catch (error) {
        if (_live(epoch)) {
          setState(() {
            _refusal = error;
            _mustRead = true;
          });
        }
      } catch (_) {
        if (_live(epoch)) {
          setState(() {
            _errorId = 'assessment.learner.load_failed';
            _mustRead = true;
          });
        }
      } finally {
        _end(epoch);
      }
    }
  }

  Future<void> _openCourse() async {
    if (_busy) return;
    final target = _courseTarget;
    if (target == null) return;
    final epoch = _epoch;
    final route = ModalRoute.of(context);
    _begin(_FamilyRequest.course);
    try {
      ref.invalidate(courseEntryViewProvider(target.courseId));
      final entry = await ref.read(
        courseEntryViewProvider(target.courseId).future,
      );
      if (!mounted || !_live(epoch) || route?.isCurrent != true) return;
      if (!assessmentIdentityMatches(entry.course.id, target.courseId) ||
          !isValidSlug(entry.course.slug)) {
        throw StateError('Course target changed');
      }
      context.go(RoutePath.courseWithSlug(entry.course.slug));
    } catch (_) {
      if (_live(epoch) && route?.isCurrent == true) {
        setState(() => _courseFailed = true);
      }
    } finally {
      _end(epoch);
    }
  }

  Widget _recovery(SurfaceTextBundle? neutral, {String? textId}) =>
      AssessmentAsyncView(
        key: const ValueKey('family-recovery'),
        text: neutral,
        textId: textId ?? 'assessment.learner.result.load_failed',
        loading: _busy,
        onRetry: _busy ? null : () => unawaited(_refresh()),
      );

  Widget _action(
    FamilyAttemptAction action,
    FamilyAttemptActionTarget? target,
    SurfacePresentation presentation,
    SurfaceTextBundle text,
  ) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (presentation.optional('next') case final String next) Text(next),
        if (presentation.optional('cooldown') case final String cooldown)
          Text(cooldown),
        if (action == FamilyAttemptAction.resume ||
            action == FamilyAttemptAction.start)
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey('family-next-action'),
            onPressed: _locked ? null : () => unawaited(_next(action, target)),
            child: Text(presentation.text('cta')),
          ),
        if (action == FamilyAttemptAction.wait ||
            action == FamilyAttemptAction.back)
          TextButton(
            key: const ValueKey('family-refresh'),
            onPressed: _busy ? null : () => unawaited(_refresh()),
            child: Text(text.text('assessment.learner.refresh')),
          ),
      ],
    );
  }

  Widget _closure(FamilyAttemptLifecycle closed) {
    final retained = closed.closure?.retainedAttempt;
    return GlassCard(
      opacity: 1,
      key: ValueKey('family-closure-${closed.attempt.id}'),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (closed.displayNumber case final int number) Text('$number.'),
          Text(
            closed.presentation.text('title'),
            style: Theme.of(context).textTheme.titleLarge,
          ),
          Text(closed.presentation.text('identity')),
          Text(closed.presentation.text('body')),
          if (closed.presentation.optional('retained') case final String label)
            Text(label),
          if (retained != null)
            TextButton(
              key: ValueKey('family-retained-${retained.id}'),
              onPressed: _locked
                  ? null
                  : () => unawaited(_readAttempt(retained.id)),
              child: Text(retained.label),
            ),
          _action(
            closed.nextAction,
            closed.actionTarget,
            closed.presentation,
            closed.text,
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((scope) => scope.cacheKey), (
      before,
      after,
    ) {
      if (before == after) return;
      final dialog = _dialog;
      if (dialog?.isActive == true) dialog!.navigator?.removeRoute(dialog);
      setState(() {
        _epoch += 1;
        _owner = after;
        _lifecycle = null;
        _overview = null;
        _contextData = null;
        _answers.clear();
        _index = 0;
        _accepted = false;
        _request = null;
        _mustRead = false;
        _startUnknown = false;
        _startCommand = null;
        _conductCommandRefused = false;
        _cancelCommandId = null;
        _readTargetId = null;
        _errorId = null;
        _refusal = null;
        _evidenceRecovery = null;
        _recoveryAttemptId = null;
        _recoveryCommandId = null;
        _showIntro = false;
        _courseFailed = false;
      });
      unawaited(_refresh());
    });
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    final text = _text;
    if (text == null || text.isEmpty) {
      if (_evidenceRecovery case final EvidenceRecovery recovery) {
        return ListView(
          padding: const EdgeInsets.all(20),
          children: [
            _EvidenceRecoveryCard(
              recovery: recovery,
              busy: _busy,
              onAction: () => unawaited(_actOnEvidenceRecovery()),
            ),
            if (_errorId case final String error)
              AssessmentAsyncView(
                key: const ValueKey('family-command-error'),
                text: neutral,
                textId: error,
              ),
          ],
        );
      }
      if (_refusal case final AssessmentRefusal refusal
          when refusal.message.isNotEmpty) {
        return ListView(
          padding: const EdgeInsets.all(20),
          children: [
            _RefusalCard(refusal: refusal),
            _recovery(neutral, textId: 'assessment.learner.load_failed'),
          ],
        );
      }
      return _recovery(
        neutral,
        textId:
            _errorId ??
            (_mustRead
                ? 'assessment.learner.load_failed'
                : 'assessment.learner.loading'),
      );
    }
    final lifecycle = _lifecycle;
    final overview = _overview;
    final result = lifecycle?.result;
    final invalidResult =
        lifecycle?.state == FamilyAttemptState.submitted &&
        (result == null ||
            !assessmentIdentityMatches(
              result.attemptId,
              lifecycle!.attempt.id,
            ) ||
            result.presentation.optional('title') == null ||
            (!result.passed && result.presentation.optional('body') == null) ||
            (result.pendingPractice &&
                result.presentation.optional('body') == null) ||
            (result.passed &&
                !result.pendingPractice &&
                result.credential?.assessmentVersion != lifecycle.version) ||
            (result.passed &&
                !result.pendingPractice &&
                !DiplomaIssuedView.applies(result) &&
                !(DiplomaIssuedView.hasOriginalCredential(result) &&
                    result.credential!.status == 'revoked' &&
                    ['title', 'body', 'record'].every(
                      (f) =>
                          result.credential!.presentation.optional(f) != null,
                    ))));
    if (invalidResult) return _recovery(neutral);
    final target = _courseTarget;
    final requiredTexts = {
      'assessment.learner.refresh',
      'assessment.learner.attempt.leave',
      if (_mustRead) 'assessment.learner.result.reload',
      if (_showIntro && _contextData != null) ...{
        'assessment.learner.attempt.unsaved_answers',
        AssessmentLearnerTextIds.diplomaIntroCta,
        if (_contextData!.diploma!.checklist.isNotEmpty)
          AssessmentLearnerTextIds.gateChecklistTitle,
        if (_contextData!.state == AssessmentGateState.ready) ...{
          AssessmentLearnerTextIds.diplomaConductTitle,
          AssessmentLearnerTextIds.diplomaConductAccept,
          CredentialConductTextIds.title,
          CredentialConductTextIds.body,
        },
      },
      if (target != null &&
          result?.passed == true &&
          result!.credential?.profileActionAvailable == false &&
          result.credential?.status == 'active')
        CredentialIssuedTextIds.back,
      if (_startUnknown || _courseFailed) 'assessment.learner.retry',
      if (target != null) AssessmentLearnerTextIds.resultBack,
      if (lifecycle?.isOpen == true) ...{
        AssessmentLearnerTextIds.questionProgress,
        AssessmentLearnerTextIds.questionNext,
        'assessment.learner.submit',
      },
    };
    if (!requiredTexts.every(text.has)) return _recovery(neutral);
    if (lifecycle?.isOpen == true) {
      try {
        questionProgressText(
          text: text,
          n: lifecycle!.questions[_index].n,
          total: lifecycle.questions.length,
        );
      } catch (_) {
        return _recovery(neutral);
      }
    }
    return ListView(
      key: const ValueKey('family-assessment-flow'),
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      children: [
        if (_evidenceRecovery case final EvidenceRecovery recovery)
          _EvidenceRecoveryCard(
            recovery: recovery,
            busy: _busy,
            onAction: () => unawaited(_actOnEvidenceRecovery()),
          ),
        if (_refusal case final AssessmentRefusal refusal
            when refusal.message.isNotEmpty)
          _RefusalCard(refusal: refusal),
        if (_errorId case final String error)
          AssessmentAsyncView(
            key: const ValueKey('family-command-error'),
            text: text.has(error) ? text : neutral,
            textId: error,
          ),
        if (_busy) const LinearProgressIndicator(),
        if (_request == _FamilyRequest.submit &&
            text.has('assessment.learner.submitting'))
          Text(text.text('assessment.learner.submitting')),
        if (_request == _FamilyRequest.cancel &&
            text.has('assessment.learner.attempt.cancelling'))
          Text(text.text('assessment.learner.attempt.cancelling')),
        if (_mustRead)
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey('assessment-reload-result'),
            onPressed: _busy ? null : () => unawaited(_refresh()),
            child: Text(text.text('assessment.learner.result.reload')),
          ),
        if (lifecycle != null) ...[
          Text(
            lifecycle.presentation.text('identity'),
            key: const ValueKey('family-attempt-identity'),
          ),
          if (lifecycle.isOpen) ...[
            Text(lifecycle.presentation.text('title')),
            Text(lifecycle.presentation.text('body')),
            Text(lifecycle.presentation.text('unsaved_answers')),
            _QuestionStep(
              start: lifecycle.asStart,
              index: _index,
              text: text,
              busy: _locked,
              allowUnanswered: true,
              selected: _answers[lifecycle.questions[_index].id] ?? const [],
              onSelect: (values) {
                if (!_locked) {
                  setState(
                    () => _answers[lifecycle.questions[_index].id] = List.of(
                      values,
                    ),
                  );
                }
              },
              onNext: () {
                if (_locked) return;
                if (_index + 1 < lifecycle.questions.length) {
                  setState(() => _index += 1);
                } else {
                  unawaited(_submit());
                }
              },
            ),
            Text(lifecycle.presentation.text('leave_hint')),
            if (text.has('assessment.learner.attempt.cancel'))
              TextButton(
                key: const ValueKey('family-cancel'),
                onPressed: _locked ? null : () => unawaited(_confirmCancel()),
                child: Text(text.text('assessment.learner.attempt.cancel')),
              ),
          ] else if (result != null) ...[
            _ResultView(
              result: result,
              text: text,
              busy: _busy,
              onRetry: () => unawaited(_refresh()),
              onBack: target == null || _busy
                  ? null
                  : () => unawaited(_openCourse()),
              onOpenLesson: (_) {},
              onDiplomaAction: (action) =>
                  unawaited(_openDiplomaAction(action)),
              onSeeProfile: () {
                if (!_busy) context.goNamed(AppRoute.profile);
              },
            ),
            _action(
              lifecycle.nextAction,
              lifecycle.actionTarget,
              lifecycle.presentation,
              text,
            ),
          ] else
            _closure(lifecycle),
        ] else if (overview != null) ...[
          if (overview.openAttempt case final FamilyAttemptLifecycle open) ...[
            Text(overview.presentation.text('title')),
            Text(open.presentation.text('identity')),
            Text(open.presentation.text('body')),
            Text(open.presentation.text('unsaved_answers')),
            _action(
              overview.nextAction,
              overview.actionTarget,
              overview.presentation,
              text,
            ),
          ] else if (_showIntro && _contextData != null) ...[
            if (text.has('assessment.learner.attempt.unsaved_answers'))
              Text(text.text('assessment.learner.attempt.unsaved_answers')),
            _Intro(
              data: _contextData!,
              text: _contextData!.text,
              busy: _locked || _startUnknown,
              accepted: _accepted,
              onAccepted: (value) => setState(() => _accepted = value),
              onStart: () => unawaited(_start()),
            ),
            if (_startUnknown && !_mustRead && _startCommand != null)
              FilledButton(
                style: assessmentFilledButtonStyle(),
                key: const ValueKey('family-retry-start'),
                onPressed: _busy ? null : () => unawaited(_start(retry: true)),
                child: Text(text.text('assessment.learner.retry')),
              ),
          ] else
            _action(
              overview.nextAction,
              overview.actionTarget,
              overview.presentation,
              text,
            ),
          for (final closed in overview.closures) _closure(closed),
        ] else
          _recovery(neutral),
        if (target != null &&
            (lifecycle?.isOpen == true ||
                lifecycle?.closure != null ||
                _refusal != null))
          TextButton(
            key: const ValueKey('assessment-back'),
            onPressed: _busy ? null : () => unawaited(_openCourse()),
            child: Text(text.text(AssessmentLearnerTextIds.resultBack)),
          ),
        if (_courseFailed)
          Padding(
            key: const ValueKey('assessment-course-return-error'),
            padding: const EdgeInsets.only(top: 12),
            child: Column(
              children: [
                const Icon(Icons.cloud_off_outlined),
                Text(text.text(AssessmentLearnerTextIds.resultBack)),
                TextButton(
                  key: const ValueKey('assessment-course-return-retry'),
                  onPressed: _busy ? null : () => unawaited(_openCourse()),
                  child: Text(text.text('assessment.learner.retry')),
                ),
              ],
            ),
          ),
        TextButton(
          key: const ValueKey('family-leave'),
          focusNode: _leaveButtonFocus,
          onPressed: () => unawaited(_requestLeave(fromButton: true)),
          child: Text(text.text('assessment.learner.attempt.leave')),
        ),
      ],
    );
  }
}

class _EvidenceRecoveryCard extends StatelessWidget {
  const _EvidenceRecoveryCard({
    required this.recovery,
    required this.busy,
    required this.onAction,
  });

  final EvidenceRecovery recovery;
  final bool busy;
  final VoidCallback onAction;

  @override
  Widget build(BuildContext context) => GlassCard(
    opacity: 1,
    key: const ValueKey<String>('diploma-recovery'),
    padding: const EdgeInsets.all(20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          recovery.body,
          key: const ValueKey<String>('diploma-recovery-body'),
          style: Theme.of(context).textTheme.bodyMedium,
        ),
        const SizedBox(height: 12),
        FilledButton(
          key: const ValueKey<String>('diploma-recovery-action'),
          style: assessmentFilledButtonStyle(),
          onPressed: busy ? null : onAction,
          child: Text(recovery.action.label),
        ),
      ],
    ),
  );
}
