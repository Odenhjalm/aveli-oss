import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/assessments/operator/operator_assessments_page.dart'
    show OperatorAssessmentSurface;
import 'package:aveli/shared/theme/design_tokens.dart';
import 'pro_operator_models.dart';
import 'pro_operator_providers.dart';

class ProOperatorNavigation extends ConsumerWidget {
  const ProOperatorNavigation({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final queue = ref.watch(proOperatorQueueProvider(null)).asData?.value;
    if (queue == null) return const SizedBox.shrink();
    return TextButton.icon(
      key: const ValueKey('admin-nav-pro'),
      onPressed: () => context.goNamed(AppRoute.adminPro),
      style: TextButton.styleFrom(
        foregroundColor: DesignTokens.buttonForegroundColor,
      ),
      icon: const Icon(Icons.verified_user_outlined),
      label: Text(queue.presentation.title ?? queue.presentation.body),
    );
  }
}

class ProReviewEntry extends ConsumerWidget {
  const ProReviewEntry({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final queue = ref.watch(proOperatorQueueProvider(null)).asData?.value;
    final label = queue?.entryLabel;
    if (label == null) return const SizedBox.shrink();
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton.icon(
        key: const ValueKey('pro-review-entry'),
        onPressed: () => context.pushNamed(AppRoute.proReview),
        icon: const Icon(Icons.verified_user_outlined),
        label: Text(label),
      ),
    );
  }
}

class ProOperatorPage extends ConsumerStatefulWidget {
  const ProOperatorPage({
    super.key,
    this.applicationRef,
    this.subjectRef,
    this.memberReviewer = false,
  });
  final String? applicationRef;
  final String? subjectRef;

  final bool memberReviewer;
  @override
  ConsumerState<ProOperatorPage> createState() => _ProOperatorPageState();
}

class _ProOperatorPageState extends ConsumerState<ProOperatorPage> {
  String? _application;
  String? _subject;
  String? _cursor;
  final _previous = <String?>[];
  bool _busy = false;
  String? _message;
  String? _pendingCommand;
  final _search = TextEditingController();
  ProAccountsQuery _accounts = (status: null, query: '', cursor: null);
  bool _showAccounts = false;

  @override
  void initState() {
    super.initState();
    _application = widget.applicationRef;
    _subject = widget.subjectRef;
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(proOperatorQueueProvider);
    ref.invalidate(proOperatorAccountsProvider);
    if (_application case final ref_?) {
      ref.invalidate(proOperatorReviewProvider(ref_));
    }
    if (_subject case final ref_?) {
      ref.invalidate(proOperatorAccountProvider(ref_));
    }
    setState(() => _message = null);
  }

  Future<void> _run(
    SurfaceTexts texts,
    Future<ProDecisionReceipt> Function(String commandId) call,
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
    } on ProRefusal catch (refusal) {
      _pendingCommand = null;
      if (mounted) setState(() => _message = refusal.message);
    } on ProUnknownOutcome catch (unknown) {
      _pendingCommand = unknown.commandId;
      if (mounted) {
        setState(
          () => _message = texts.text('pro.error.processing_unavailable'),
        );
      }
    } on ProSurfaceDark {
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
          .read(proOperatorRepositoryProvider)
          .command(commandId);
      _pendingCommand = null;
      _refresh();
      if (mounted) setState(() => _message = read.receipt.presentation.body);
    } on ProRefusal catch (refusal) {
      if (mounted) setState(() => _message = refusal.message);
    } on ProSurfaceDark {
      if (mounted) setState(() => _message = null);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final queueRead = ref.watch(proOperatorQueueProvider(_cursor));
    final queue = queueRead.valueOrNull;
    if (queue == null) {
      return Scaffold(
        key: const ValueKey('pro-operator-empty'),
        backgroundColor: Colors.white,
        body: Center(
          child: queueRead.isLoading
              ? const CircularProgressIndicator()
              : queueRead.hasError
              ? IconButton(
                  key: const ValueKey('pro-operator-retry'),
                  icon: const Icon(Icons.refresh),
                  onPressed: _refresh,
                )
              : const SizedBox.shrink(),
        ),
      );
    }
    final texts = SurfaceTexts(queue.text);
    Widget content;
    if (_application case final applicationRef?) {
      content = ref
          .watch(proOperatorReviewProvider(applicationRef))
          .when(
            skipLoadingOnRefresh: false,
            data: (review) => _ReviewPanel(
              key: ValueKey('review-${review.revision}'),
              review: review,
              texts: texts,
              enabled: !_busy,
              pendingCommand: _pendingCommand,
              onDecide: (outcome, reason) => _run(
                texts,
                (id) => ref
                    .read(proOperatorRepositoryProvider)
                    .decide(
                      review,
                      outcome: outcome,
                      reasonCode: reason,
                      commandId: id,
                    ),
              ),
              onReadPending: () => _readPending(texts),
              onOpenAccount: widget.memberReviewer
                  ? null
                  : () => setState(() {
                      _subject = review.subjectRef;
                      _application = null;
                    }),
              onBack: () => setState(() => _application = null),
            ),
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (error, _) =>
                _Refusal(error: error, texts: texts, onRetry: _refresh),
          );
    } else if (_subject case final subjectRef?) {
      content = ref
          .watch(proOperatorAccountProvider(subjectRef))
          .when(
            skipLoadingOnRefresh: false,
            data: (account) => _AccountPanel(
              key: ValueKey('account-${account.revision}'),
              account: account,
              texts: texts,
              enabled: !_busy,
              pendingCommand: _pendingCommand,
              onSuspend: (reason) => _run(
                texts,
                (id) => ref
                    .read(proOperatorRepositoryProvider)
                    .suspend(account, reasonCode: reason, commandId: id),
              ),
              onReinstatement: (outcome) => _run(
                texts,
                (id) => ref
                    .read(proOperatorRepositoryProvider)
                    .reinstatement(account, outcome: outcome, commandId: id),
              ),
              onReadPending: () => _readPending(texts),
              onBack: () => setState(() => _subject = null),
            ),
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (error, _) =>
                _Refusal(error: error, texts: texts, onRetry: _refresh),
          );
    } else if (_showAccounts) {
      content = _accountsList(texts);
    } else {
      content = _queueList(queue, texts);
    }
    if (widget.memberReviewer) {
      final title = queue.presentation.title ?? queue.presentation.body;
      return AbsorbPointer(
        absorbing: _busy,
        child: Scaffold(
          key: const ValueKey('pro-review-member'),
          appBar: AppBar(title: Text(queue.entryLabel ?? title)),
          body: SafeArea(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Align(
                    alignment: Alignment.centerRight,
                    child: IconButton(
                      key: const ValueKey('pro-operator-refresh'),
                      tooltip: texts.text('pro.bootstrap.operator.retry'),
                      icon: const Icon(Icons.refresh),
                      onPressed: _refresh,
                    ),
                  ),
                  if (_message case final message?)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Text(
                        message,
                        key: const ValueKey('pro-operator-message'),
                      ),
                    ),
                  content,
                ],
              ),
            ),
          ),
        ),
      );
    }
    return AbsorbPointer(
      absorbing: _busy,
      child: AdminShell(
        activeDestination: AdminShellDestination.pro,
        title: queue.presentation.title ?? queue.presentation.body,
        subtitle: queue.presentation.body,
        child: OperatorAssessmentSurface(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 12,
                children: [
                  OutlinedButton(
                    key: const ValueKey('pro-operator-queue-tab'),
                    onPressed: () => setState(() {
                      _showAccounts = false;
                      _application = null;
                      _subject = null;
                    }),
                    child: Text(
                      queue.presentation.title ?? queue.presentation.body,
                    ),
                  ),
                  OutlinedButton(
                    key: const ValueKey('pro-operator-accounts-tab'),
                    onPressed: () => setState(() {
                      _showAccounts = true;
                      _application = null;
                      _subject = null;
                    }),
                    child: Text(texts.text('pro.operator.accounts.title')),
                  ),
                  IconButton(
                    key: const ValueKey('pro-operator-refresh'),
                    tooltip: texts.text('pro.bootstrap.operator.retry'),
                    icon: const Icon(Icons.refresh),
                    onPressed: _refresh,
                  ),
                ],
              ),
              if (_message case final message?)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 8),
                  child: Text(
                    message,
                    key: const ValueKey('pro-operator-message'),
                  ),
                ),
              content,
            ],
          ),
        ),
      ),
    );
  }

  Widget _queueList(ProQueue queue, SurfaceTexts texts) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(
        queue.presentation.body,
        style: Theme.of(context).textTheme.titleMedium,
      ),
      for (final item in queue.items)
        Card(
          child: ListTile(
            key: ValueKey('pro-queue-${item.applicationRef}'),
            title: Text(item.subjectDisplay ?? ''),
            subtitle: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(item.submittedDisplay),
                if (item.blockPresentation case final block?) Text(block.body),
              ],
            ),
            onTap: () => setState(() => _application = item.applicationRef),
          ),
        ),
      Wrap(
        spacing: 12,
        children: [
          if (_previous.isNotEmpty)
            OutlinedButton(
              onPressed: () => setState(() => _cursor = _previous.removeLast()),
              child: const Icon(Icons.arrow_back),
            ),
          if (queue.nextCursor case final cursor?)
            OutlinedButton(
              key: const ValueKey('pro-queue-more'),
              onPressed: () => setState(() {
                _previous.add(_cursor);
                _cursor = cursor;
              }),
              child: Text(queue.moreLabel!),
            ),
        ],
      ),
    ],
  );

  Widget _accountsList(SurfaceTexts texts) {
    final read = ref.watch(proOperatorAccountsProvider(_accounts));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TextField(
          key: const ValueKey('pro-accounts-search'),
          controller: _search,
          decoration: InputDecoration(
            suffixIcon: IconButton(
              icon: const Icon(Icons.search),
              onPressed: () => setState(() {
                _accounts = (
                  status: _accounts.status,
                  query: _search.text,
                  cursor: null,
                );
              }),
            ),
          ),
          onSubmitted: (value) => setState(() {
            _accounts = (status: _accounts.status, query: value, cursor: null);
          }),
        ),
        Wrap(
          spacing: 8,
          children: [
            for (final status in const [
              null,
              'active',
              'approved',
              'suspended',
            ])
              ChoiceChip(
                key: ValueKey('pro-accounts-filter-${status ?? 'all'}'),
                label: Text(
                  status == null
                      ? texts.text('pro.operator.accounts.title')
                      : texts.text('pro.operator.status.$status'),
                ),
                selected: _accounts.status == status,
                onSelected: (_) => setState(() {
                  _accounts = (
                    status: status,
                    query: _accounts.query,
                    cursor: null,
                  );
                }),
              ),
          ],
        ),
        read.when(
          skipLoadingOnRefresh: false,
          data: (list) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(list.presentation.body),
              for (final item in list.items)
                Card(
                  child: ListTile(
                    key: ValueKey('pro-account-${item.subjectRef}'),
                    title: Text(item.subjectDisplay ?? ''),
                    subtitle: Text(
                      item.suspensionLabel == null
                          ? item.statusLabel
                          : '${item.statusLabel} · ${item.suspensionLabel}',
                    ),
                    onTap: () => setState(() => _subject = item.subjectRef),
                  ),
                ),
              if (list.nextCursor case final cursor?)
                OutlinedButton(
                  onPressed: () => setState(() {
                    _accounts = (
                      status: _accounts.status,
                      query: _accounts.query,
                      cursor: cursor,
                    );
                  }),
                  child: Text(list.moreLabel!),
                ),
            ],
          ),
          loading: () => const Center(child: CircularProgressIndicator()),
          error: (error, _) =>
              _Refusal(error: error, texts: texts, onRetry: _refresh),
        ),
      ],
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
    if (error is ProSurfaceDark) return const SizedBox.shrink();
    final message = error is ProRefusal
        ? (error as ProRefusal).message
        : texts.text('pro.bootstrap.operator.load_failed');
    return Column(
      children: [
        Text(message, key: const ValueKey('pro-operator-refusal')),
        TextButton(
          onPressed: onRetry,
          child: Text(texts.text('pro.bootstrap.operator.retry')),
        ),
      ],
    );
  }
}

class _Profile extends StatelessWidget {
  const _Profile(this.profile);
  final ProK1Profile profile;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      if (profile.photoUrl case final url?)
        Image.network(
          url,
          width: 72,
          height: 72,
          errorBuilder: (_, _, _) => const SizedBox.shrink(),
        ),
      if (profile.displayName case final name?)
        Text(name, style: Theme.of(context).textTheme.titleMedium),
      if (profile.bio case final bio?) Text(bio),
    ],
  );
}

class _Basis extends StatelessWidget {
  const _Basis({
    required this.applications,
    required this.decisions,
    required this.rights,
    required this.diplomas,
  });
  final List<ProApplicationRow> applications;
  final List<ProDecisionRow> decisions;
  final List<ProFamilyRightRow> rights;
  final List<ProValidDiploma> diplomas;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      for (final diploma in diplomas) Text(diploma.familyTitle),
      for (final application in applications)
        Text(
          application.stateLabel,
          key: ValueKey('pro-application-${application.applicationRef}'),
        ),
      for (final decision in decisions)
        Text('${decision.decidedDisplay} · ${decision.presentation.body}'),
      for (final right in rights)
        Text('${right.familyTitle} · ${right.presentation.body}'),
    ],
  );
}

class _ReasonPicker extends StatefulWidget {
  const _ReasonPicker({
    required this.action,
    required this.enabled,
    required this.onSubmit,
  });
  final ProOperatorAction action;
  final bool enabled;
  final void Function(String reasonCode) onSubmit;
  @override
  State<_ReasonPicker> createState() => _ReasonPickerState();
}

class _ReasonPickerState extends State<_ReasonPicker> {
  String? _reason;
  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(
        child: DropdownButton<String>(
          key: ValueKey('pro-reason-${widget.action.kind}'),
          hint: Text(widget.action.reasonSelectorLabel!),
          value: _reason,
          items: [
            for (final option in widget.action.reasonOptions)
              DropdownMenuItem(value: option.code, child: Text(option.label)),
          ],
          onChanged: widget.enabled
              ? (value) => setState(() => _reason = value)
              : null,
        ),
      ),
      FilledButton(
        key: ValueKey('pro-action-${widget.action.kind}'),
        onPressed: widget.enabled && _reason != null
            ? () => widget.onSubmit(_reason!)
            : null,
        child: Text(widget.action.label),
      ),
    ],
  );
}

class _ReviewPanel extends StatelessWidget {
  const _ReviewPanel({
    super.key,
    required this.review,
    required this.texts,
    required this.enabled,
    required this.pendingCommand,
    required this.onDecide,
    required this.onReadPending,
    required this.onOpenAccount,
    required this.onBack,
  });
  final ProReview review;
  final SurfaceTexts texts;
  final bool enabled;
  final String? pendingCommand;
  final void Function(String outcome, String? reason) onDecide;
  final VoidCallback onReadPending, onBack;

  final VoidCallback? onOpenAccount;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      TextButton(onPressed: onBack, child: const Icon(Icons.arrow_back)),
      Text(
        review.presentation.title ?? '',
        style: Theme.of(context).textTheme.titleLarge,
      ),
      Text(review.presentation.body, key: const ValueKey('pro-review-status')),
      Text(review.submittedDisplay),
      _Profile(review.profile),
      _Basis(
        applications: review.basis.applications,
        decisions: review.basis.decisions,
        rights: review.basis.familyRights,
        diplomas: review.basis.validDiplomas,
      ),
      if (review.blockPresentation case final block?)
        Text(block.body, key: const ValueKey('pro-review-block')),
      if (pendingCommand != null)
        TextButton(
          key: const ValueKey('pro-read-command'),
          onPressed: enabled ? onReadPending : null,
          child: Text(texts.text('pro.action.read_command')),
        )
      else
        for (final action in review.actions)
          if (action.kind == 'approve')
            FilledButton(
              key: const ValueKey('pro-action-approve'),
              onPressed: enabled ? () => onDecide('approve', null) : null,
              child: Text(action.label),
            )
          else
            _ReasonPicker(
              action: action,
              enabled: enabled,
              onSubmit: (reason) => onDecide('reject', reason),
            ),
      if (onOpenAccount != null)
        TextButton(
          key: const ValueKey('pro-open-account'),
          onPressed: onOpenAccount,
          child: Text(texts.text('pro.operator.account.title')),
        ),
    ],
  );
}

class _AccountPanel extends StatelessWidget {
  const _AccountPanel({
    super.key,
    required this.account,
    required this.texts,
    required this.enabled,
    required this.pendingCommand,
    required this.onSuspend,
    required this.onReinstatement,
    required this.onReadPending,
    required this.onBack,
  });
  final ProAccount account;
  final SurfaceTexts texts;
  final bool enabled;
  final String? pendingCommand;
  final void Function(String reason) onSuspend;
  final void Function(String outcome) onReinstatement;
  final VoidCallback onReadPending, onBack;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      TextButton(onPressed: onBack, child: const Icon(Icons.arrow_back)),
      Text(
        account.presentation.title ?? '',
        style: Theme.of(context).textTheme.titleLarge,
      ),
      Text(
        account.presentation.body,
        key: const ValueKey('pro-account-status'),
      ),
      if (account.suspensionLabel case final label?)
        Text(label, key: const ValueKey('pro-account-suspension')),
      _Profile(account.profile),
      _Basis(
        applications: account.applications,
        decisions: account.decisions,
        rights: account.familyRights,
        diplomas: account.validDiplomas,
      ),
      if (account.blockPresentation case final block?)
        Text(block.body, key: const ValueKey('pro-account-block')),
      if (pendingCommand != null)
        TextButton(
          key: const ValueKey('pro-read-command'),
          onPressed: enabled ? onReadPending : null,
          child: Text(texts.text('pro.action.read_command')),
        )
      else
        for (final action in account.actions)
          if (action.kind == 'suspend')
            _ReasonPicker(action: action, enabled: enabled, onSubmit: onSuspend)
          else
            OutlinedButton(
              key: ValueKey('pro-action-${action.kind}'),
              onPressed: enabled ? () => onReinstatement(action.kind) : null,
              child: Text(action.label),
            ),
    ],
  );
}
