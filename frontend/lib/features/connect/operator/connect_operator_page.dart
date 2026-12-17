import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/assessments/operator/operator_assessments_page.dart'
    show OperatorAssessmentSurface;
import 'package:aveli/shared/theme/design_tokens.dart';
import 'connect_operator_models.dart';
import 'connect_operator_providers.dart';

const _entryQuery = (queue: 'escalated', name: '', cursor: null);

class ConnectOperatorNavigation extends ConsumerWidget {
  const ConnectOperatorNavigation({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final read = ref.watch(connectOperatorNavigationProvider);
    final label = read.isLoading ? null : read.asData?.value;
    if (label == null) return const SizedBox.shrink();
    return TextButton.icon(
      key: const ValueKey('admin-nav-connect'),
      onPressed: () => context.goNamed(AppRoute.adminConnect),
      style: TextButton.styleFrom(
        foregroundColor: DesignTokens.buttonForegroundColor,
      ),
      icon: const Icon(Icons.account_balance_outlined),
      label: Text(label),
    );
  }
}

class ConnectOperatorPage extends ConsumerWidget {
  const ConnectOperatorPage({super.key, this.subjectRef, this.showAdminNavigation = false});
  final String? subjectRef;
  final bool showAdminNavigation;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(authSessionScopeProvider);
    if (!session.isAuthenticated) return const SizedBox.shrink();
    return _ConnectWorkspace(key: ValueKey(session.cacheKey), subjectRef: subjectRef, showAdminNavigation: showAdminNavigation);
  }
}

class _ConnectWorkspace extends ConsumerStatefulWidget {
  const _ConnectWorkspace({super.key, this.subjectRef, required this.showAdminNavigation});
  final String? subjectRef;
  final bool showAdminNavigation;

  @override
  ConsumerState<_ConnectWorkspace> createState() => _ConnectOperatorPageState();
}

class _ConnectOperatorPageState extends ConsumerState<_ConnectWorkspace> {
  String? _subject;
  ConnectListQuery _query = _entryQuery;
  final _previous = <String?>[];
  bool _busy = false;
  String? _message;
  String? _pendingCommand;
  final _search = TextEditingController();

  @override
  void initState() {
    super.initState();
    _subject = widget.subjectRef;
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(connectOperatorQueueProvider);
    if (_subject case final ref_?) {
      ref.invalidate(connectOperatorAccountProvider(ref_));
    }
    setState(() => _message = null);
  }

  Future<void> _run(
    SurfaceTexts texts,
    Future<ConnectOperatorReceipt> Function(String commandId) call,
  ) async {
    final commandId = _pendingCommand ?? const Uuid().v4();
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final receipt = await call(commandId);
      _pendingCommand = null;
      _refresh();
      if (mounted) setState(() => _message = receipt.presentation.body);
    } on ConnectRefusal catch (refusal) {
      _pendingCommand = null;
      if (mounted) {
        _refresh();
        setState(() => _message = refusal.message);
      }
    } on ConnectUnknownOutcome catch (unknown) {
      _pendingCommand = unknown.commandId;
      if (mounted) {
        setState(
          () => _message = texts.text('connect.error.processing_unavailable'),
        );
      }
    } on ConnectSurfaceDark {
      _pendingCommand = null;
      if (mounted) setState(() => _message = null);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _readPending(SurfaceTexts texts) async {
    final commandId = _pendingCommand;
    if (commandId == null) return;
    setState(() => _busy = true);
    try {
      final read = await ref
          .read(connectOperatorRepositoryProvider)
          .command(commandId);
      _pendingCommand = null;
      _refresh();
      if (mounted) setState(() => _message = read.receipt.presentation.body);
    } on ConnectRefusal catch (refusal) {
      if (mounted) setState(() => _message = refusal.message);
    } on ConnectSurfaceDark {
      if (mounted) setState(() => _message = null);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final entryRead = ref.watch(connectOperatorQueueProvider(_entryQuery));
    final entry = entryRead.isLoading ? null : entryRead.asData?.value;
    if (entry == null) {
      return Scaffold(
        key: const ValueKey('connect-operator-empty'),
        backgroundColor: Colors.white,
        body: Center(
          child: entryRead.isLoading
              ? const CircularProgressIndicator()
              : entryRead.hasError
              ? IconButton(
                  key: const ValueKey('connect-operator-retry'),
                  icon: const Icon(Icons.refresh),
                  onPressed: _refresh,
                )
              : const SizedBox.shrink(),
        ),
      );
    }
    final texts = SurfaceTexts(entry.text);
    final Widget content;
    if (_subject case final subjectRef?) {
      content = ref
          .watch(connectOperatorAccountProvider(subjectRef))
          .when(
            skipLoadingOnRefresh: false,
            data: (account) => _AccountPanel(
              key: ValueKey('connect-account-${account.revision}'),
              account: account,
              texts: texts,
              enabled: !_busy,
              pendingCommand: _pendingCommand,
              onResume: () => _run(
                texts,
                (id) => ref
                    .read(connectOperatorRepositoryProvider)
                    .resumeCreation(account, commandId: id),
              ),
              onReview: (outcome) => _run(
                texts,
                (id) => ref
                    .read(connectOperatorRepositoryProvider)
                    .review(account, outcome: outcome, commandId: id),
              ),
              onClosure: (outcome) => _run(
                texts,
                (id) => ref
                    .read(connectOperatorRepositoryProvider)
                    .closureDecision(account, outcome: outcome, commandId: id),
              ),
              onReadPending: () => _readPending(texts),
              onBack: () => setState(() => _subject = null),
            ),
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (error, _) =>
                _Refusal(error: error, texts: texts, onRetry: _refresh),
          );
    } else {
      content = _list(texts);
    }
    final title = entry.presentation.title ?? entry.presentation.body;
    final panel = OperatorAssessmentSurface(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 8,
                children: [
                  for (final queue in connectOperatorQueues)
                    ChoiceChip(
                      key: ValueKey('connect-queue-$queue'),
                      label: Text(texts.text('connect.operator.queue.$queue')),
                      selected: _query.queue == queue,
                      onSelected: (_) => setState(() {
                        _query = (queue: queue, name: '', cursor: null);
                        _previous.clear();
                        _subject = null;
                      }),
                    ),
                  IconButton(
                    key: const ValueKey('connect-operator-refresh'),
                    tooltip: texts.text('connect.bootstrap.operator.retry'),
                    icon: const Icon(Icons.refresh),
                    onPressed: _refresh,
                  ),
                ],
              ),
              TextField(
                key: const ValueKey('connect-lookup'),
                controller: _search,
                decoration: InputDecoration(
                  labelText: texts.text('connect.operator.lookup.label'),
                  suffixIcon: IconButton(
                    icon: const Icon(Icons.search),
                    onPressed: () => _lookup(_search.text),
                  ),
                ),
                onSubmitted: _lookup,
              ),
              if (_message case final message?)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  child: Text(
                    message,
                    key: const ValueKey('connect-operator-message'),
                  ),
                ),
              content,
            ],
          ),
        );
    return AbsorbPointer(
      absorbing: _busy,
      child: widget.showAdminNavigation
          ? AdminShell(activeDestination: AdminShellDestination.connect,
              title: title, subtitle: entry.selectionLabel, child: panel)
          : Scaffold(appBar: AppBar(title: Text(title)),
              body: ListView(padding: const EdgeInsets.all(16), children: [panel])),
    );
  }

  void _lookup(String value) {
    if (value.trim().isEmpty) return;
    setState(() {
      _query = (queue: null, name: value.trim(), cursor: null);
      _previous.clear();
      _subject = null;
    });
  }

  Widget _list(SurfaceTexts texts) {
    final read = ref.watch(connectOperatorQueueProvider(_query));
    return read.when(
      skipLoadingOnRefresh: false,
      data: (list) {
        if (list == null) return const SizedBox.shrink();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              list.selectionLabel,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Text(list.presentation.body),
            for (final item in list.items)
              Card(
                child: ListTile(
                  key: ValueKey('connect-item-${item.subjectRef}'),
                  title: Text(item.subjectDisplay),
                  subtitle: Text(
                    item.dormancyLabel == null
                        ? item.statusLabel
                        : '${item.statusLabel} · ${item.dormancyLabel}',
                  ),
                  onTap: () => setState(() => _subject = item.subjectRef),
                ),
              ),
            Wrap(
              spacing: 12,
              children: [
                if (_previous.isNotEmpty)
                  OutlinedButton(
                    onPressed: () => setState(() {
                      _query = (
                        queue: _query.queue,
                        name: _query.name,
                        cursor: _previous.removeLast(),
                      );
                    }),
                    child: const Icon(Icons.arrow_back),
                  ),
                if (list.nextCursor case final cursor?)
                  OutlinedButton(
                    key: const ValueKey('connect-list-more'),
                    onPressed: () => setState(() {
                      _previous.add(_query.cursor);
                      _query = (
                        queue: _query.queue,
                        name: _query.name,
                        cursor: cursor,
                      );
                    }),
                    child: Text(list.moreLabel!),
                  ),
              ],
            ),
          ],
        );
      },
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (error, _) =>
          _Refusal(error: error, texts: texts, onRetry: _refresh),
    );
  }
}

class SurfaceTexts {
  const SurfaceTexts(this.bundle);
  final dynamic bundle;
  String text(String id) => bundle.text(id) as String;
}

class _Refusal extends StatelessWidget {
  const _Refusal({
    required this.error,
    required this.texts,
    required this.onRetry,
  });
  final Object error;
  final SurfaceTexts texts;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) {
    if (error is ConnectSurfaceDark) return const SizedBox.shrink();
    final message = error is ConnectRefusal
        ? (error as ConnectRefusal).message
        : texts.text('connect.bootstrap.operator.load_failed');
    return Column(
      children: [
        Text(message, key: const ValueKey('connect-operator-refusal')),
        TextButton(
          onPressed: onRetry,
          child: Text(texts.text('connect.bootstrap.operator.retry')),
        ),
      ],
    );
  }
}

class _AccountPanel extends StatelessWidget {
  const _AccountPanel({
    super.key,
    required this.account,
    required this.texts,
    required this.enabled,
    required this.pendingCommand,
    required this.onResume,
    required this.onReview,
    required this.onClosure,
    required this.onReadPending,
    required this.onBack,
  });
  final ConnectOperatorAccount account;
  final SurfaceTexts texts;
  final bool enabled;
  final String? pendingCommand;
  final VoidCallback onResume;
  final void Function(String outcome) onReview;
  final void Function(String outcome) onClosure;
  final VoidCallback onReadPending;
  final VoidCallback onBack;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      TextButton(onPressed: onBack, child: const Icon(Icons.arrow_back)),
      Text(
        account.presentation.title ?? account.presentation.body,
        style: Theme.of(context).textTheme.titleLarge,
      ),
      Text(account.subjectDisplay, key: const ValueKey('connect-subject-display')),
      Text(account.statusLabel, key: const ValueKey('connect-account-status')),
      if (account.providerAccountValue case final value?)
        Text(
          '${account.providerAccountLabel}: $value',
          key: const ValueKey('connect-provider-account'),
        ),
      if (account.readiness case final readiness?) ...[
        Text('${readiness.label}: ${readiness.value}'),
        Text('${readiness.observedLabel}: ${readiness.observedDisplay}'),
      ],
      Text('${account.creationLabel}: ${account.creationValue}'),
      if (account.dormancyLabel case final dormancy?) ...[
        Text(dormancy, key: const ValueKey('connect-dormancy')),
        Text('${account.reviewDueLabel}: ${account.reviewDueDisplay}'),
      ],
      if (account.closureLabel case final closure?) ...[
        Text(closure, style: Theme.of(context).textTheme.titleSmall),
        for (final reason in account.closureReasonLabels) Text('• $reason'),
      ],
      for (final decision in account.decisions)
        Text('${decision.decidedDisplay}: ${decision.presentation.body}'),
      if (account.blockPresentation case final block?)
        Text(block.body, key: const ValueKey('connect-decision-block')),
      if (pendingCommand != null)
        OutlinedButton(
          key: const ValueKey('connect-read-pending'),
          onPressed: enabled ? onReadPending : null,
          child: Text(texts.text('connect.action.read_command')),
        ),
      Wrap(
        spacing: 12,
        children: [
          for (final action in account.actions)
            if (action.kind == 'resume_creation')
              FilledButton(
                key: const ValueKey('connect-action-resume_creation'),
                onPressed: enabled ? onResume : null,
                child: Text(action.label),
              )
            else
              for (final outcome in action.outcomes)
                FilledButton(
                  key: ValueKey('connect-action-${action.kind}-$outcome'),
                  onPressed: enabled
                      ? () => action.kind == 'review'
                            ? onReview(outcome)
                            : onClosure(outcome)
                      : null,
                  child: Text(
                    '${action.label}: ${texts.text('connect.operator.action.$outcome')}',
                  ),
                ),
        ],
      ),
    ],
  );
}
