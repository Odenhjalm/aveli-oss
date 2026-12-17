import 'dart:convert';
import 'dart:typed_data';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import '../data/seller_directory_repository.dart';
import 'seller_directory.dart' show SellerDirectoryRecovery;

class SellerListingChoicePanel extends ConsumerStatefulWidget {
  const SellerListingChoicePanel({super.key});
  @override
  ConsumerState<SellerListingChoicePanel> createState() =>
      _SellerListingChoicePanelState();
}

class _SellerListingChoicePanelState
    extends ConsumerState<SellerListingChoicePanel> {
  SellerListingChoice? _choice;
  Map<String, String> _texts = const {};
  String? _selected, _message, _commandBody, _commandId;
  bool _loading = true, _saving = false, _hidden = false, _failed = false;
  bool _needsCurrentNotice = false;
  int _generation = 0;
  String t(String key) => _texts['marketplace.$key'] ?? '';

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  bool _current(int generation, SellerDirectoryRepository repo) =>
      mounted &&
      generation == _generation &&
      identical(repo, ref.read(sellerDirectoryRepositoryProvider));

  Future<void> _load() async {
    if (!mounted) return;
    final generation = ++_generation;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    setState(() {
      _loading = true;
      _failed = false;
      _choice = null;
      _message = null;
      _hidden = false;
      _needsCurrentNotice = false;
    });
    try {
      final result = await repo.listingChoice();
      if (!_current(generation, repo)) return;
      setState(() {
        _choice = result;
        _texts = result.texts;
        _selected = result.noticeIsCurrent && result.choice != 'unset'
            ? result.choice
            : null;
        _hidden = !result.actions.contains('choose_listing');
        _commandBody = _commandId = null;
      });
    } catch (error) {
      if (!_current(generation, repo)) return;
      setState(() {
        _failed = true;
        if (error is SellerDirectoryRefusal) {
          _texts = error.texts;
          _message = error.message;
          _hidden = const [403, 404, 410].contains(error.status);
        }
      });
    } finally {
      if (_current(generation, repo)) setState(() => _loading = false);
    }
  }

  Future<void> _save() async {
    final choice = _choice;
    final selected = _selected;
    if (_saving ||
        _needsCurrentNotice ||
        choice == null ||
        selected == null ||
        !choice.actions.contains('choose_listing'))
      return;
    final generation = _generation;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final body = jsonEncode([choice.revision, selected, choice.noticeVersion]);
    if (_commandBody != body) {
      _commandBody = body;
      _commandId = const Uuid().v4();
    }
    final command = _commandId!;
    setState(() {
      _saving = true;
      _message = null;
    });
    try {
      await repo.saveChoice(
        commandId: command,
        revision: choice.revision,
        choice: selected,
        noticeVersion: choice.noticeVersion,
      );
      if (!_current(generation, repo)) return;
      await _load();
      if (!mounted ||
          !identical(repo, ref.read(sellerDirectoryRepositoryProvider)))
        return;
      if (_choice != null) setState(() => _message = t('listing.saved'));
    } catch (error) {
      if (!_current(generation, repo)) return;
      setState(() {
        if (error is SellerDirectoryRefusal) {
          _texts = error.texts;
          _message = error.message;
          _needsCurrentNotice = error.status == 409;
        } else {
          _message = t('error.unavailable');
        }
      });
    } finally {
      if (mounted &&
          identical(repo, ref.read(sellerDirectoryRepositoryProvider))) {
        setState(() => _saving = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(sellerDirectoryRepositoryProvider, (previous, next) {
      if (identical(previous, next)) return;
      _generation++;
      setState(() {
        _choice = null;
        _selected = null;
        _texts = const {};
        _message = _commandBody = _commandId = null;
        _saving = false;
        _hidden = false;
        _failed = false;
      });
      _load();
    });
    if (_hidden) return const SizedBox.shrink();
    if (_loading)
      return const Padding(
        padding: EdgeInsets.all(16),
        child: Center(child: CircularProgressIndicator()),
      );
    if (_failed)
      return SellerDirectoryRecovery(
        texts: _texts,
        message: _message,
        onRetry: _load,
      );
    final choice = _choice;
    if (choice == null) return const SizedBox.shrink();
    final status = !choice.noticeIsCurrent && choice.choice != 'unset'
        ? 'listing.obsolete'
        : choice.choice == 'yes' && choice.noticeIsCurrent
        ? 'listing.current'
        : choice.choice == 'no'
        ? 'listing.hidden'
        : 'listing.unset';
    return Card(
      key: const Key('seller-listing-choice'),
      margin: const EdgeInsets.all(12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(
              header: true,
              child: Text(
                t('listing.title'),
                style: Theme.of(context).textTheme.titleLarge,
              ),
            ),
            const SizedBox(height: 8),
            Text(t(status), key: const Key('listing-current-status')),
            const SizedBox(height: 12),
            Text(t('listing.notice'), key: const Key('listing-notice')),
            RadioGroup<String>(
              groupValue: _selected,
              onChanged: (value) {
                if (!_saving) setState(() => _selected = value);
              },
              child: Column(
                children: [
                  for (final value in const ['yes', 'no'])
                    RadioListTile<String>(
                      key: ValueKey('listing-choice-$value'),
                      value: value,
                      enabled: !_saving,
                      title: Text(t('listing.$value')),
                    ),
                ],
              ),
            ),
            if (_message != null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(_message!, key: const Key('listing-message')),
              ),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                FilledButton(
                  key: const Key('listing-save'),
                  onPressed: _saving || _selected == null || _needsCurrentNotice
                      ? null
                      : _save,
                  child: Text(t(_saving ? 'listing.saving' : 'listing.save')),
                ),
                if (_needsCurrentNotice)
                  TextButton(
                    onPressed: _saving ? null : _load,
                    child: Text(t('retry')),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class SellerVisibilityEntry extends ConsumerWidget {
  const SellerVisibilityEntry({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final presentation = ref
        .watch(sellerVisibilityPresentationProvider)
        .asData
        ?.value;
    if (presentation == null ||
        !presentation.actions.any(
          (action) => action == 'withdraw' || action == 'export',
        )) {
      return const SizedBox.shrink();
    }
    final label = presentation.texts['marketplace.privacy.menu'];
    if (label == null) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: OutlinedButton.icon(
        key: const Key('seller-visibility-entry'),
        onPressed: () => context.pushNamed(AppRoute.sellerVisibility),
        icon: const Icon(Icons.visibility_outlined),
        label: Text(label),
      ),
    );
  }
}

class SellerVisibilityPage extends ConsumerStatefulWidget {
  const SellerVisibilityPage({super.key});
  @override
  ConsumerState<SellerVisibilityPage> createState() =>
      _SellerVisibilityPageState();
}

class _SellerVisibilityPageState extends ConsumerState<SellerVisibilityPage> {
  bool _busy = false, _done = false;
  String? _commandId, _message;
  Map<String, String> _commandTexts = const {};
  int _generation = 0, _exportGeneration = 0;
  DialogRoute<bool>? _dialog;
  bool _exportLoading = false, _exportSaving = false;
  SellerListingExportFile? _exportFile;
  String? _exportMessage;
  Map<String, String> _exportTexts = const {};

  void _closeDialog() {
    final dialog = _dialog;
    _dialog = null;
    if (dialog != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (dialog.isActive) dialog.navigator?.removeRoute(dialog);
      });
    }
  }

  void _resetExport() {
    _exportGeneration++;
    _exportLoading = _exportSaving = false;
    _exportFile = null;
    _exportMessage = null;
    _exportTexts = const {};
  }

  @override
  void dispose() {
    _exportGeneration++;
    _closeDialog();
    super.dispose();
  }

  bool _current(int generation, SellerDirectoryRepository repo) =>
      mounted &&
      generation == _generation &&
      identical(repo, ref.read(sellerDirectoryRepositoryProvider));

  bool _ownsExport(
    int generation,
    int accountGeneration,
    SellerDirectoryRepository repo,
  ) =>
      generation == _exportGeneration && _current(accountGeneration, repo);

  bool _canExport() =>
      ref
          .read(sellerVisibilityPresentationProvider)
          .asData
          ?.value
          ?.actions
          .contains('export') ==
      true;

  Future<void> _readExport(SellerDirectoryBootstrap presentation) async {
    if (_busy || _exportLoading || _exportSaving || !_canExport()) return;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final accountGeneration = _generation;
    final generation = ++_exportGeneration;
    setState(() {
      _exportLoading = true;
      _exportFile = null;
      _exportMessage = null;
      _exportTexts = presentation.texts;
    });
    final collector = SellerListingExportCollector();
    try {
      do {
        if (!_ownsExport(generation, accountGeneration, repo) || !_canExport()) {
          return;
        }
        final page = await repo.listingExportPage(cursor: collector.nextCursor);
        if (!_ownsExport(generation, accountGeneration, repo) || !_canExport()) {
          return;
        }
        collector.add(page);
        _exportTexts = page.texts;
      } while (!collector.isComplete);
      final file = collector.finish();
      setState(() {
        _exportFile = file;
        _exportMessage = _exportTexts['marketplace.export.ready'];
      });
    } catch (error) {
      if (!_ownsExport(generation, accountGeneration, repo)) return;
      setState(() {
        _exportFile = null;
        if (error is SellerDirectoryRefusal) {
          _exportTexts = error.texts;
          _exportMessage = error.message;
        } else {
          _exportMessage = _exportTexts['marketplace.export.failed'];
        }
      });
    } finally {
      if (_ownsExport(generation, accountGeneration, repo)) {
        setState(() => _exportLoading = false);
      }
    }
  }

  Future<void> _saveExport() async {
    final file = _exportFile;
    if (file == null ||
        _busy ||
        _exportLoading ||
        _exportSaving ||
        !_canExport()) {
      return;
    }
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final accountGeneration = _generation, generation = _exportGeneration;
    final bytes = Uint8List.fromList(
      utf8.encode(const JsonEncoder.withIndent('  ').convert(file.data) + '\n'),
    );
    setState(() {
      _exportSaving = true;
      _exportMessage = _exportTexts['marketplace.export.ready'];
    });
    try {
      await FilePicker.platform.saveFile(
        dialogTitle: _exportTexts['marketplace.export.save'],
        fileName: file.fileName,
        type: FileType.custom,
        allowedExtensions: const ['json'],
        bytes: bytes,
      );
    } catch (_) {
      if (!_ownsExport(generation, accountGeneration, repo) || !_canExport()) {
        return;
      }
      setState(() {
        _exportMessage = _exportTexts['marketplace.export.save_failed'];
      });
    } finally {
      if (_ownsExport(generation, accountGeneration, repo)) {
        setState(() => _exportSaving = false);
      }
    }
  }

  Future<void> _withdraw(SellerDirectoryBootstrap presentation) async {
    if (_busy ||
        _exportLoading ||
        _exportSaving ||
        _done ||
        _dialog != null ||
        !presentation.actions.contains('withdraw')) {
      return;
    }
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final generation = _generation;
    final texts = presentation.texts;
    String t(String key) => texts['marketplace.$key'] ?? '';
    final dialog = DialogRoute<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(t('privacy.confirm')),
        content: Text(t('privacy.body')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(t('cancel')),
          ),
          FilledButton(
            key: const Key('listing-withdraw-confirm'),
            onPressed: () => Navigator.pop(context, true),
            child: Text(t('privacy.delist')),
          ),
        ],
      ),
    );
    _dialog = dialog;
    final confirmed = await Navigator.of(
      context,
      rootNavigator: true,
    ).push(dialog);
    if (identical(_dialog, dialog)) _dialog = null;
    if (confirmed != true || !_current(generation, repo)) return;
    _commandId ??= const Uuid().v4();
    setState(() {
      _resetExport();
      _busy = true;
      _message = null;
    });
    try {
      await repo.withdraw(commandId: _commandId!);
      if (!_current(generation, repo)) return;
      setState(() {
        _done = true;
        _message = t('privacy.success');
      });
    } catch (error) {
      if (!_current(generation, repo)) return;
      setState(() {
        if (error is SellerDirectoryRefusal) {
          _commandTexts = error.texts;
          _message = error.message;
        } else {
          _message = t('error.unavailable');
        }
      });
    } finally {
      if (_current(generation, repo)) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(sellerDirectoryRepositoryProvider, (previous, next) {
      if (identical(previous, next)) return;
      _generation++;
      _closeDialog();
      setState(() {
        _busy = _done = false;
        _commandId = _message = null;
        _commandTexts = const {};
        _resetExport();
      });
    });
    ref.listen(sellerVisibilityPresentationProvider, (previous, next) {
      if (next.asData?.value?.actions.contains('export') == true) return;
      if (_exportLoading ||
          _exportSaving ||
          _exportFile != null ||
          _exportMessage != null) {
        setState(_resetExport);
      }
    });
    final state = ref.watch(sellerVisibilityPresentationProvider);
    final presentation = state.asData?.value;
    final error = state.asError?.error;
    final texts =
        presentation?.texts ??
        (error is SellerDirectoryRefusal ? error.texts : _commandTexts);
    String t(String key) => texts['marketplace.$key'] ?? '';
    final canWithdraw = presentation?.actions.contains('withdraw') == true;
    final canExport = presentation?.actions.contains('export') == true;
    final occupied = _busy || _exportLoading || _exportSaving;
    return AppScaffold(
      title: t('privacy.menu'),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (state.isLoading) const Center(child: CircularProgressIndicator()),
          if (!state.isLoading && !canWithdraw && !canExport)
            SellerDirectoryRecovery(
              texts: texts,
              message: error is SellerDirectoryRefusal
                  ? error.message
                  : texts['marketplace.error.not_available'],
              onRetry: () =>
                  ref.invalidate(sellerVisibilityPresentationProvider),
            ),
          if (canWithdraw || canExport) ...[
            Text(t('privacy.body')),
            const SizedBox(height: 16),
          ],
          if (canWithdraw) ...[
            if (_message != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 16),
                child: Text(
                  _message!,
                  key: const Key('listing-withdraw-message'),
                ),
              ),
            if (!_done)
              FilledButton.icon(
                key: const Key('listing-withdraw'),
                onPressed: occupied ? null : () => _withdraw(presentation!),
                icon: const Icon(Icons.visibility_off_outlined),
                label: Text(t(_busy ? 'listing.saving' : 'privacy.delist')),
              ),
          ],
          if (canExport) ...[
            const SizedBox(height: 24),
            FilledButton.icon(
              key: const Key('listing-export'),
              onPressed: occupied ? null : () => _readExport(presentation!),
              icon: const Icon(Icons.download_outlined),
              label: Text(t(_exportLoading ? 'export.loading' : 'export.action')),
            ),
            if (_exportMessage != null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 16),
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    _exportMessage!,
                    key: const Key('listing-export-message'),
                  ),
                ),
              ),
            if (_exportFile != null)
              OutlinedButton.icon(
                key: const Key('listing-export-save'),
                onPressed: occupied ? null : _saveExport,
                icon: const Icon(Icons.save_alt_outlined),
                label: Text(t('export.save')),
              ),
          ],
        ],
      ),
    );
  }
}
