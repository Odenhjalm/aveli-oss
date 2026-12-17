import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'connect_account_models.dart';
import 'connect_account_providers.dart';

enum ConnectReturnContext {
  finalExamResult('final_exam_result'),
  requirementsView('requirements_view'),
  diplomaView('diploma_view');

  const ConnectReturnContext(this.wireName);
  final String wireName;
}

ConnectReturnContext? connectReturnContext(String segment) => switch (segment) {
  'result' => ConnectReturnContext.finalExamResult,
  'requirements' => ConnectReturnContext.requirementsView,
  'diploma_view' => ConnectReturnContext.diplomaView,
  _ => null,
};

String connectReturnDestination(
  ConnectReturnContext context,
  String contextRef,
) => switch (context) {
  ConnectReturnContext.finalExamResult => RoutePath.assessmentAttemptWithId(
    contextRef,
  ),
  ConnectReturnContext.requirementsView =>
    RoutePath.diplomaRequirementsWithFamily(contextRef),
  ConnectReturnContext.diplomaView => RoutePath.ownDiplomaWithFamily(
    contextRef,
  ),
};

class ConnectAccountReturnPage extends ConsumerStatefulWidget {
  const ConnectAccountReturnPage({
    super.key,
    required this.memberContext,
    required this.contextRef,
    required this.outcome,
  });
  final ConnectReturnContext memberContext;
  final String contextRef, outcome;
  @override
  ConsumerState<ConnectAccountReturnPage> createState() =>
      _ConnectAccountReturnPageState();
}

class _ConnectAccountReturnPageState
    extends ConsumerState<ConnectAccountReturnPage>
    with WidgetsBindingObserver {
  Object? _owner;
  int _epoch = 0;
  String _commandId = const Uuid().v4();
  bool _unknown = false, _busy = false, _denied = false;
  bool _foreground = true;
  SurfaceTextBundle _texts = SurfaceTextBundle.empty;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _owner = ref.read(authSessionScopeProvider).cacheKey;
    unawaited(_refresh());
  }

  @override
  void didUpdateWidget(covariant ConnectAccountReturnPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.contextRef != widget.contextRef ||
        oldWidget.memberContext != widget.memberContext ||
        oldWidget.outcome != widget.outcome) {
      _reset();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _epoch++;
    super.dispose();
  }

  bool _live(int epoch) =>
      mounted &&
      _foreground &&
      epoch == _epoch &&
      _owner == ref.read(authSessionScopeProvider).cacheKey;
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final active =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (active == _foreground) return;
    _foreground = active;
    _epoch++;
    _busy = false;
    if (mounted) setState(() {});
    if (active) unawaited(_refresh());
  }

  void _reset() {
    _epoch++;
    _commandId = const Uuid().v4();
    _unknown = false;
    _busy = false;
    _texts = SurfaceTextBundle.empty;
    _denied = _owner == null;
    if (mounted) setState(() {});
    unawaited(_refresh());
  }

  void _return(int epoch) {
    if (!_live(epoch) ||
        _owner == null ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    context.go(
      connectReturnDestination(widget.memberContext, widget.contextRef),
    );
  }

  Future<void> _refresh() async {
    if (_busy || !_foreground || _owner == null) return;
    final epoch = ++_epoch;
    final commandId = _commandId;
    final memberContext = widget.memberContext.wireName;
    final contextRef = widget.contextRef;
    final repository = ref.read(connectAccountRepositoryProvider);
    setState(() {
      _busy = true;
      _denied = false;
    });
    try {
      if (_texts.isEmpty) {
        final texts = await repository.bootstrap();
        if (!_live(epoch)) return;
        setState(() => _texts = texts);
      }
      if (_unknown) {
        try {
          final receipt = await repository.command(commandId);
          if (!_live(epoch)) return;
          if (receipt.commandId != commandId ||
              receipt.kind != 'account_step' ||
              receipt.step == null) {
            throw StateError(
              'Refresh receipt does not match the original command',
            );
          }
          _unknown = false;
          _return(epoch);
          return;
        } on ConnectRefusal catch (failure) {
          if (failure.code != 'connect_command_not_found') rethrow;
        }
      }
      _unknown = true;
      await repository.refreshStatus(
        context: memberContext,
        contextRef: contextRef,
        commandId: commandId,
      );
      if (!_live(epoch)) return;
      _unknown = false;
      _return(epoch);
    } on ConnectSurfaceDark {
      _return(epoch);
    } on ConnectUnknownOutcome {
      if (_live(epoch)) _unknown = true;
    } on ConnectRefusal catch (failure) {
      if (_live(epoch)) {
        _denied = const {401, 403}.contains(failure.status);
        _unknown = false;
      }
    } on DioException catch (failure) {
      if (_live(epoch)) {
        _denied = const {401, 403}.contains(failure.response?.statusCode);
      }
    } catch (_) {
    } finally {
      if (_live(epoch)) setState(() => _busy = false);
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
      _reset();
    });
    final suffix = _denied
        ? 'posture_denied'
        : _busy
        ? 'loading'
        : 'load_failed';
    if (!_foreground || _owner == null) return const SizedBox.shrink();
    return AppScaffold(
      title: '',
      neutralBackground: true,
      body: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (_busy) const CircularProgressIndicator(),
          if (_texts.textOrNull('connect.bootstrap.member.$suffix')
              case final body?)
            Text(body),
          if (!_busy && !_denied)
            if (_texts.textOrNull('connect.bootstrap.member.retry')
                case final label?)
              TextButton(
                key: const ValueKey('connect-return-retry'),
                onPressed: () => unawaited(_refresh()),
                child: Text(label),
              )
            else
              IconButton(
                key: const ValueKey('connect-return-retry'),
                onPressed: () => unawaited(_refresh()),
                icon: const Icon(Icons.refresh),
              ),
        ],
      ),
    );
  }
}
