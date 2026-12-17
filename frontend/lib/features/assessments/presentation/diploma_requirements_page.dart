import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/assessments/presentation/diploma_issued_view.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'package:aveli/features/practice/student/student_page.dart';
import 'package:aveli/features/practice/materials/practice_material_models.dart';
import 'package:aveli/features/practice/materials/practice_material_panel.dart';
import 'package:aveli/features/pro/member/pro_member_element.dart';
import 'package:aveli/features/pro/operator/pro_operator_page.dart'
    show ProReviewEntry;
import 'package:aveli/shared/widgets/app_scaffold.dart';

class DiplomaRequirementsRead {
  DiplomaRequirementsRead.fromResponse(
    Object? raw, {
    required String familyId,
    String? expectedRound,
    String? expectedVersion,
  }) {
    final value = practiceMap(raw);
    practiceClosed(value, const {
      'read_state',
      'course_family_id',
      'qualification_round_ref',
      'requirements_version_ref',
      'requirements_version_preview_ref',
      'items',
      'preview_items',
      'practice_definition',
      'practice_definition_preview',
      'diploma_progress',
      'credential',
      'actions',
      'optional_pro',
      'presentation',
      'text_bundles',
    });
    state = practiceString(value['read_state']);
    if (!const {'preview', 'pinned', 'historical_legacy'}.contains(state) ||
        !assessmentIdentityMatches(
          value['course_family_id'] as String?,
          familyId,
        )) {
      throw StateError('Invalid requirements identity or state');
    }
    material = state == 'historical_legacy'
        ? null
        : PracticeMaterialDefinition.fromRequirements(value);
    roundRef = practiceNullableString(value['qualification_round_ref']);
    versionRef = practiceNullableString(value['requirements_version_ref']);
    if (state == 'pinned' && (roundRef == null || versionRef == null)) {
      throw StateError('Pinned requirements lack their identity');
    }
    if ((expectedRound != null &&
            !assessmentIdentityMatches(roundRef, expectedRound)) ||
        (expectedVersion != null &&
            !assessmentIdentityMatches(versionRef, expectedVersion))) {
      throw StateError('Requirements changed the requested round');
    }
    presentation = practicePresentation(
      value['presentation'],
      requiredFields: const {'title', 'body'},
    );
    text = SurfaceTextBundle.parseRequired(
      value['text_bundles'],
      bundleIds: const {'assessment.learner.v1'},
    );
    final rawProgress = value['diploma_progress'];
    progress = rawProgress == null
        ? null
        : DiplomaProgress.fromResponse(rawProgress);
    if (state != 'preview' && progress == null) {
      throw StateError('Completed requirements read lacks diploma progress');
    }
    if (progress != null &&
        (progress!.qualificationRoundRef != roundRef ||
            progress!.requirementsVersionRef != versionRef)) {
      throw StateError('Requirements and diploma progress disagree');
    }
    final credential = value['credential'];
    credentialId = credential == null
        ? null
        : practiceString(practiceMap(credential)['credential_id']);
    if (progress?.state == 'issued' && credentialId == null ||
        progress?.pendingPractice == true && credentialId != null) {
      throw StateError('Requirements and original credential disagree');
    }
    actions = List.unmodifiable(
      practiceList(value['actions'] ?? []).map(DiplomaAction.fromResponse),
    );
    if (actions.any(
      (a) => !assessmentIdentityMatches(a.target['course_family_id'], familyId),
    )) {
      throw StateError('Requirements action belongs to another family');
    }
    final rawItems = value[state == 'preview' ? 'preview_items' : 'items'];
    items = List.unmodifiable(
      rawItems == null
          ? <SurfacePresentation>[]
          : practiceList(rawItems).map((raw) {
              final item = practiceMap(raw);
              practiceClosed(item, const {
                'requirement_type',
                'fulfilled',
                'presentation',
              });
              if (!const {
                'subtests',
                'final_exam',
                'practice',
              }.contains(item['requirement_type'])) {
                throw StateError('Unknown diploma requirement');
              }
              practiceBool(item['fulfilled']);
              return practicePresentation(
                item['presentation'],
                requiredFields: const {'title', 'body'},
              );
            }),
    );
  }
  late final String state;
  late final String? roundRef, versionRef, credentialId;
  late final DiplomaProgress? progress;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
  late final List<SurfacePresentation> items;
  late final List<DiplomaAction> actions;
  late final PracticeMaterialDefinition? material;
}

class DiplomaRestartRead {
  DiplomaRestartRead.fromResponse(
    Object? raw, {
    required String familyId,
    required String revokedId,
  }) {
    final value = practiceMap(raw);
    practiceClosed(value, const {
      'course_family_id',
      'assessment_id',
      'restart_target',
      'next_action',
      'presentation',
      'action_target',
      'opening',
      'conduct_text_version',
      'conduct',
      'next_attempt_at',
      'text_bundles',
    });
    if (!assessmentIdentityMatches(
          value['course_family_id'] as String?,
          familyId,
        ) ||
        !assessmentIdentityMatches(
          practiceMap(value['restart_target'])['revoked_credential_id']
              as String?,
          revokedId,
        )) {
      throw StateError('Restart context changed its original credential');
    }
    assessmentId = practiceString(value['assessment_id']);
    action = practiceString(value['next_action']);
    if (!const {
      'start',
      'resume',
      'wait',
      'view_requirements',
    }.contains(action)) {
      throw StateError('Unknown restart action');
    }
    target = value['action_target'] == null
        ? const {}
        : practiceMap(value['action_target']);
    if (action == 'resume') {
      practiceClosed(target, const {'attempt_id'});
      practiceString(target['attempt_id']);
    } else if (action == 'view_requirements') {
      practiceClosed(target, const {
        'course_family_id',
        'qualification_round_ref',
        'requirements_version_ref',
      });
      if (target['course_family_id'] != familyId) {
        throw StateError('Restart requirement family changed');
      }
      practiceString(target['qualification_round_ref']);
      practiceString(target['requirements_version_ref']);
    } else if (action == 'wait' && target.isNotEmpty) {
      throw StateError('Waiting restart cannot authorize a target');
    }
    presentation = practicePresentation(
      value['presentation'],
      requiredFields: action == 'wait' ? const {'status'} : const {'label'},
    );
    text = SurfaceTextBundle.parseRequired(
      value['text_bundles'],
      bundleIds: const {'assessment.learner.v1'},
    );
    conduct = value['conduct'] == null
        ? null
        : practicePresentation(
            value['conduct'],
            requiredFields: const {'title', 'body', 'accept_label'},
          );
    conductVersion = value['conduct_text_version'] as int?;
    if (action == 'start' &&
        (conduct == null ||
            (conductVersion ?? 0) < 1 ||
            target['assessment_id'] != assessmentId ||
            practiceMap(target['restart_target'])['revoked_credential_id'] !=
                revokedId)) {
      throw StateError('Incomplete restart authority');
    }
  }
  late final String assessmentId, action;
  late final Map<String, Object?> target;
  late final SurfacePresentation presentation;
  late final SurfacePresentation? conduct;
  late final int? conductVersion;
  late final SurfaceTextBundle text;
}

class DiplomaRequirementsRepository {
  DiplomaRequirementsRepository(this.client);
  final Dio client;
  Future<DiplomaRestartRead> restart(
    String familyId,
    String revokedId, {
    CancelToken? cancelToken,
  }) async => DiplomaRestartRead.fromResponse(
    await practiceGet(
      client,
      '/course-families/${Uri.encodeComponent(familyId)}/diploma-restart-context',
      query: {'revoked_credential_id': revokedId},
      cancelToken: cancelToken,
    ),
    familyId: familyId,
    revokedId: revokedId,
  );
  Future<DiplomaRequirementsRead> read(
    String familyId, {
    String? roundRef,
    String? versionRef,
    CancelToken? cancelToken,
  }) async {
    if ((roundRef == null) != (versionRef == null)) {
      throw StateError('An exact requirements read needs both references');
    }
    final response = await practiceGet(
      client,
      roundRef == null
          ? ApiPaths.diplomaRequirements(familyId)
          : ApiPaths.exactDiplomaRequirements(familyId, roundRef),
      query: versionRef == null
          ? null
          : {'requirements_version_ref': versionRef},
      cancelToken: cancelToken,
    );
    return DiplomaRequirementsRead.fromResponse(
      response,
      familyId: familyId,
      expectedRound: roundRef,
      expectedVersion: versionRef,
    );
  }
}

final diplomaRequirementsRepositoryProvider = Provider(
  (ref) => DiplomaRequirementsRepository(ref.watch(apiClientProvider).raw),
);

class DiplomaRequirementsPage extends ConsumerStatefulWidget {
  const DiplomaRequirementsPage({
    super.key,
    required this.familyId,
    this.roundRef,
    this.versionRef,
    this.diplomaView = false,
    this.restartCredentialId,
  });
  final String familyId;
  final String? roundRef, versionRef, restartCredentialId;
  final bool diplomaView;
  @override
  ConsumerState<DiplomaRequirementsPage> createState() =>
      _DiplomaRequirementsPageState();
}

class _DiplomaRequirementsPageState
    extends ConsumerState<DiplomaRequirementsPage> {
  DiplomaRequirementsRead? _value;
  DiplomaGatePayload? _issuedGate;
  Object? _owner;
  CancelToken? _cancel;
  int _epoch = 0;
  bool _loading = true,
      _actionBusy = false,
      _accepted = false,
      _actionFailed = false;
  DiplomaRestartRead? _restart;
  String? _revokedId;
  FamilyAttemptStartCommand? _restartCommand;

  @override
  void initState() {
    super.initState();
    _owner = ref.read(authSessionScopeProvider).cacheKey;
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant DiplomaRequirementsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.familyId != widget.familyId ||
        oldWidget.roundRef != widget.roundRef ||
        oldWidget.versionRef != widget.versionRef ||
        oldWidget.diplomaView != widget.diplomaView ||
        oldWidget.restartCredentialId != widget.restartCredentialId) {
      unawaited(_load());
    }
  }

  @override
  void dispose() {
    _epoch++;
    _cancel?.cancel();
    super.dispose();
  }

  bool _live(int epoch) =>
      mounted &&
      epoch == _epoch &&
      _owner == ref.read(authSessionScopeProvider).cacheKey;

  Future<void> _load() async {
    final epoch = ++_epoch;
    _cancel?.cancel();
    _cancel = CancelToken();
    setState(() {
      _loading = true;
      _value = null;
      _issuedGate = null;
      _restart = null;
      _restartCommand = null;
      _revokedId = null;
      _accepted = false;
      _actionBusy = false;
      _actionFailed = false;
    });
    if (_owner == null) {
      setState(() => _loading = false);
      return;
    }
    try {
      final value = await ref
          .read(diplomaRequirementsRepositoryProvider)
          .read(
            widget.familyId,
            roundRef: widget.roundRef,
            versionRef: widget.versionRef,
            cancelToken: _cancel,
          );
      if (!_live(epoch)) return;
      DiplomaGatePayload? gate;
      if (value.credentialId != null) {
        gate = await ref
            .read(assessmentsRepositoryProvider)
            .fetchDiplomaGate(widget.familyId);
        if (!_live(epoch)) return;
        if (!assessmentIdentityMatches(gate.courseFamilyId, widget.familyId)) {
          throw StateError('Gate changed the requested family');
        }
        if (!assessmentIdentityMatches(
              gate.credential?.credentialId,
              value.credentialId,
            ) ||
            (gate.credential?.assessmentVersion ?? 0) < 1) {
          if (widget.roundRef == null) {
            throw StateError('Original credential changed during its read');
          }
          gate = null;
        }
      }
      final revoked = widget.restartCredentialId;
      final restart = revoked == null
          ? null
          : await ref
                .read(diplomaRequirementsRepositoryProvider)
                .restart(widget.familyId, revoked, cancelToken: _cancel);
      if (!_live(epoch)) return;
      setState(() {
        _restart = restart;
        _revokedId = revoked;
        _value = value;
        _issuedGate = gate;
        _loading = false;
      });
    } catch (_) {
      if (_live(epoch)) {
        setState(() {
          _value = null;
          _issuedGate = null;
          _loading = false;
        });
      }
    }
  }

  bool get _routeCurrent => ModalRoute.of(context)?.isCurrent ?? true;
  Future<void> _act(DiplomaAction action) async {
    if (_actionBusy ||
        _restartCommand != null ||
        action.target['course_family_id'] != widget.familyId) {
      return;
    }
    if (action.kind == 'view_requirements') {
      context.push(
        RoutePath.diplomaRequirementsWithFamily(
          widget.familyId,
          roundRef: action.target['qualification_round_ref'],
          requirementsVersionRef: action.target['requirements_version_ref'],
        ),
      );
      return;
    }
    final revoked = action.target['revoked_credential_id'];
    if (!const {
          'open_restart',
          'continue_qualification_round',
        }.contains(action.kind) ||
        revoked == null) {
      return;
    }
    final epoch = _epoch;
    setState(() {
      _actionBusy = true;
      _restart = null;
      _accepted = false;
      _actionFailed = false;
    });
    try {
      final value = await ref
          .read(diplomaRequirementsRepositoryProvider)
          .restart(widget.familyId, revoked, cancelToken: _cancel);
      if (!_live(epoch) || !_routeCurrent) return;
      setState(() {
        _restart = value;
        _revokedId = revoked;
      });
    } catch (_) {
      if (_live(epoch)) setState(() => _actionFailed = true);
    } finally {
      if (_live(epoch)) setState(() => _actionBusy = false);
    }
  }

  Future<void> _restartNext() async {
    final restart = _restart;
    if (_actionBusy || restart == null) return;
    if (restart.action == 'resume') {
      context.go(
        RoutePath.assessmentAttemptWithId(
          practiceString(restart.target['attempt_id']),
        ),
      );
      return;
    }
    if (restart.action == 'view_requirements') {
      if (restart.target['course_family_id'] != widget.familyId) return;
      context.go(
        RoutePath.diplomaRequirementsWithFamily(
          widget.familyId,
          roundRef: practiceString(restart.target['qualification_round_ref']),
          requirementsVersionRef: practiceString(
            restart.target['requirements_version_ref'],
          ),
        ),
      );
      return;
    }
    if (restart.action != 'start' || (!_accepted && _restartCommand == null)) {
      return;
    }
    final command = _restartCommand ??= FamilyAttemptStartCommand(
      commandId: const Uuid().v4(),
      assessmentId: restart.assessmentId,
      conductTextVersion: restart.conductVersion!,
      revokedCredentialId: _revokedId,
    );
    final epoch = _epoch;
    setState(() {
      _actionBusy = true;
      _actionFailed = false;
    });
    try {
      final result = await ref
          .read(assessmentsRepositoryProvider)
          .startFamilyAttempt(command);
      if (!_live(epoch) || !_routeCurrent) return;
      if (result.courseFamilyId != widget.familyId) {
        throw StateError('Restart changed family');
      }
      if (!mounted) return;
      context.go(RoutePath.assessmentAttemptWithId(result.attempt.id));
    } on AssessmentRefusal {
      if (_live(epoch)) {
        setState(() {
          _restartCommand = null;
          _restart = null;
          _accepted = false;
          _actionFailed = true;
        });
      }
    } catch (_) {
      if (_live(epoch)) setState(() => _actionFailed = true);
    } finally {
      if (_live(epoch)) setState(() => _actionBusy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((s) => s.cacheKey), (
      before,
      after,
    ) {
      if (before == after) return;
      _owner = after;
      unawaited(_load());
    });
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    final value = _value;
    final credential = _issuedGate?.credential;
    return AppScaffold(
      title: '',
      neutralBackground: true,
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (value == null)
            AssessmentAsyncView(
              text: neutral,
              textId: _loading
                  ? 'assessment.learner.loading'
                  : 'assessment.learner.load_failed',
              onRetry: _loading ? null : () => unawaited(_load()),
            )
          else ...[
            if (credential?.status == 'active')
              DiplomaIssuedView.credential(
                credential: credential!,
                text: _issuedGate!.text,
                onSeeProfile: () => context.go(RoutePath.profile),
              ),
            if (credential?.status == 'revoked') ...[
              Text(credential!.presentation.text('title')),
              Text(credential.presentation.text('body')),
              Text(credential.presentation.text('record')),
            ],
          ],
          if (widget.diplomaView) ...[
            ProMemberElement(
              key: ValueKey((_owner, widget.familyId)),
              courseFamilyId: widget.familyId,
            ),
            const ProReviewEntry(),
          ],
          if (value != null) ...[
            Text(
              value.presentation.text('title'),
              style: Theme.of(context).textTheme.headlineSmall,
            ),
            Text(value.presentation.text('body')),
            for (final item in value.items)
              ListTile(
                title: Text(item.text('title')),
                subtitle: Text(item.text('body')),
              ),
            for (final action in value.actions)
              TextButton(
                key: ValueKey('requirements-action-${action.kind}'),
                onPressed: _actionBusy || _restartCommand != null
                    ? null
                    : () => unawaited(_act(action)),
                child: Text(action.label),
              ),
            if (_actionFailed)
              AssessmentAsyncView(
                text: value.text,
                textId: 'assessment.learner.load_failed',
              ),
            if (_restart case final restart?) ...[
              if (restart.presentation.optional('body') case final body?)
                Text(body),
              if (restart.conduct case final conduct?) ...[
                Text(conduct.text('title')),
                Text(conduct.text('body')),
                CheckboxListTile(
                  key: const ValueKey('restart-conduct-accept'),
                  value: _accepted,
                  onChanged: _actionBusy || _restartCommand != null
                      ? null
                      : (v) => setState(() => _accepted = v == true),
                  title: Text(conduct.text('accept_label')),
                ),
              ],
              if (restart.action == 'wait')
                Text(restart.presentation.text('status'))
              else
                TextButton(
                  key: const ValueKey('requirements-restart-next'),
                  onPressed:
                      _actionBusy || restart.action == 'start' && !_accepted
                      ? null
                      : () => unawaited(_restartNext()),
                  child: Text(restart.presentation.text('label')),
                ),
            ],
            if (value.material case final material?)
              PracticeMaterialPanel(
                key: ValueKey((_owner, material.identity)),
                definition: material,
                onRefreshRequirements: () => unawaited(_load()),
              ),
            if (value.state == 'pinned')
              StudentPracticePanel(
                key: ValueKey((_owner, widget.familyId, value.roundRef)),
                familyId: widget.familyId,
                roundRef: value.roundRef!,
                showMaterials: false,
                onEvidenceChanged: () => unawaited(_load()),
              ),
            if (value.text.textOrNull('assessment.learner.refresh')
                case final label?)
              TextButton(
                onPressed: _restartCommand != null || _actionBusy
                    ? null
                    : () => unawaited(_load()),
                child: Text(label),
              ),
          ],
        ],
      ),
    );
  }
}
