import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:intl/intl.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';
import '../data/seller_directory_repository.dart';
import '../data/teacher_session_repository.dart';
import 'booking_checkout_link.dart';
import 'company_session_entry.dart';

class SellerDirectory extends ConsumerStatefulWidget {
  const SellerDirectory({super.key, required this.onReserve, this.tabIndex});
  final int? tabIndex;
  final Future<void> Function(SellerDirectoryOption option, String requestId)
  onReserve;
  @override
  ConsumerState<SellerDirectory> createState() => _SellerDirectoryState();
}

enum _View { list, seller, options }

class _SellerDirectoryState extends ConsumerState<SellerDirectory>
    with AutomaticKeepAliveClientMixin<SellerDirectory> {
  TabController? _tabs;
  bool _tabVisible = true;

  @override
  bool get wantKeepAlive => true;
  _View _view = _View.list;
  SellerDirectoryFilters _filters = const SellerDirectoryFilters();
  SellerDirectoryFilterOptions? _filterOptions;
  SellerDirectoryBounds? _bounds;
  SellerDirectoryPage? _page;
  SellerDirectoryDetail? _detail;
  SellerDirectoryOptions? _options;
  SellerDirectoryCard? _targetSeller;
  String? _targetSession;
  DateTime? _day;
  Map<String, String> _texts = const {};
  bool _loading = true, _failed = false;
  String? _error, _busyChoice;
  int _generation = 0, _account = 0;
  final _attempts = <String, String>{};
  final _scroll = ScrollController();
  int _filterPanelGeneration = 0;
  final _price = TextEditingController();
  final _filterForm = GlobalKey<FormState>();
  String? _family, _channel, _from, _to;
  int? _duration;
  DialogRoute<DateTime>? _dateDialog;

  String t(String key) => _texts['marketplace.$key'] ?? '';

  @override
  void initState() {
    super.initState();
    Future.microtask(_readList);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final next = widget.tabIndex == null
        ? null
        : DefaultTabController.maybeOf(context);
    if (identical(next, _tabs)) return;
    _tabs?.removeListener(_onTabChanged);
    _tabs = next;
    _tabVisible = next == null || next.index == widget.tabIndex;
    next?.addListener(_onTabChanged);
  }

  void _onTabChanged() {
    final visible = _tabs == null || _tabs!.index == widget.tabIndex;
    if (visible == _tabVisible || !mounted) return;
    setState(() {
      _tabVisible = visible;
      _page = null;
      _detail = null;
      _options = null;
    });
    if (visible && !_loading && _busyChoice == null) {
      _retry();
    }
  }

  @override
  void dispose() {
    _tabs?.removeListener(_onTabChanged);
    _closeDateDialog();
    _price.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _closeDateDialog() {
    final dialog = _dateDialog;
    _dateDialog = null;
    if (dialog != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (dialog.isActive) dialog.navigator?.removeRoute(dialog);
      });
    }
  }

  bool _owns(int account, int generation, SellerDirectoryRepository repo) =>
      mounted &&
      _account == account &&
      _generation == generation &&
      identical(repo, ref.read(sellerDirectoryRepositoryProvider));

  Future<void> _read(
    Future<void> Function(
      SellerDirectoryRepository repo,
      bool Function() current,
    )
    operation,
  ) async {
    if (!mounted) return;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final account = _account;
    final generation = ++_generation;
    setState(() {
      _page = null;
      _detail = null;
      _options = null;
      _loading = true;
      _failed = false;
      _error = null;
    });
    try {
      await initializeDateFormatting('sv');
      if (!_owns(account, generation, repo)) return;
      await operation(
        repo,
        () => _owns(account, generation, repo) && _tabVisible,
      );
      if (_owns(account, generation, repo)) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (_owns(account, generation, repo) &&
              _tabVisible &&
              _scroll.hasClients) {
            _scroll.jumpTo(0);
          }
        });
      }
    } catch (error) {
      if (!_owns(account, generation, repo)) return;
      setState(() {
        _failed = true;
        if (error is SellerDirectoryRefusal) {
          _texts = error.texts;
          _error = error.message;
          if (const [403, 404, 410].contains(error.status)) {
            _filterOptions = null;
            _bounds = null;
          }
        }
      });
    } finally {
      if (_owns(account, generation, repo)) setState(() => _loading = false);
    }
  }

  Future<void> _readList({String? cursor}) {
    _view = _View.list;
    final filters = _filters;
    return _read((repo, current) async {
      final result = await repo.sellers(filters: filters, cursor: cursor);
      if (!current()) return;
      setState(() {
        _page = result;
        _bounds = result.bounds;
        _filterOptions = result.availableFilters;
        _texts = result.texts;
        _targetSeller = null;
        _targetSession = null;
      });
    });
  }

  Future<void> _readSeller(SellerDirectoryCard seller, {String? cursor}) {
    _view = _View.seller;
    _targetSeller = seller;
    final filters = _filters;
    return _read((repo, current) async {
      final result = await repo.seller(
        seller.sellerRef,
        filters: filters,
        cursor: cursor,
      );
      if (!current()) return;
      setState(() {
        _detail = result;
        _targetSeller = result.seller;
        _bounds = result.bounds;
        _texts = result.texts;
      });
    });
  }

  Future<void> _readOptions(
    SellerDirectoryCard seller,
    String session,
    DateTime day, {
    String? cursor,
  }) {
    _view = _View.options;
    _targetSeller = seller;
    _targetSession = session;
    _day = day;
    final filters = _filters;
    return _read((repo, current) async {
      final result = await repo.options(
        seller.sellerRef,
        session,
        profileUserId: seller.profileUserId,
        day: sellerDirectoryDayKey(day),
        filters: filters,
        cursor: cursor,
      );
      if (!current()) return;
      setState(() {
        _options = result;
        _day = result.selectedDay;
        _bounds = result.bounds;
        _texts = result.texts;
      });
    });
  }

  Future<void> _retry() {
    switch (_view) {
      case _View.list:
        return _readList();
      case _View.seller:
        return _readSeller(_targetSeller!);
      case _View.options:
        return _readOptions(_targetSeller!, _targetSession!, _day!);
    }
  }

  Future<void> _reserve(SellerDirectoryOption option) async {
    if (_busyChoice != null || !option.actions.contains('reserve')) return;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final account = _account;
    final generation = _generation;
    final id = _attempts.putIfAbsent(
      option.selectionKey,
      () => const Uuid().v4(),
    );
    setState(() {
      _busyChoice = option.selectionKey;
      _error = null;
    });
    try {
      await widget.onReserve(option, id);
      if (!_owns(account, generation, repo)) return;
      _attempts.remove(option.selectionKey);
      await _retry();
    } catch (error) {
      if (!_owns(account, generation, repo)) return;
      setState(() {
        _error = error is TeacherSessionRefusal
            ? error.message
            : error is SellerDirectoryRefusal
            ? error.message
            : t('error.unavailable');
        if (_page == null && _detail == null && _options == null) {
          _failed = true;
        }
      });
    } finally {
      if (mounted &&
          account == _account &&
          identical(repo, ref.read(sellerDirectoryRepositoryProvider)) &&
          _busyChoice == option.selectionKey) {
        setState(() => _busyChoice = null);
      }
    }
  }

  Future<DateTime?> _pickDate(
    DateTime initial,
    DateTime first,
    DateTime last,
    String label,
  ) async {
    final account = _account;
    final repo = ref.read(sellerDirectoryRepositoryProvider);
    final dialog = DialogRoute<DateTime>(
      context: context,
      builder: (context) => Localizations.override(
        context: context,
        locale: const Locale('sv', 'SE'),
        delegates: GlobalMaterialLocalizations.delegates,
        child: DatePickerDialog(
          initialDate: initial.isBefore(first)
              ? first
              : initial.isAfter(last)
              ? last
              : initial,
          firstDate: first,
          lastDate: last,
          helpText: label,
        ),
      ),
    );
    _dateDialog = dialog;
    final result = await Navigator.of(
      context,
      rootNavigator: true,
    ).push(dialog);
    if (identical(_dateDialog, dialog)) _dateDialog = null;
    if (!mounted ||
        account != _account ||
        !identical(repo, ref.read(sellerDirectoryRepositoryProvider)) ||
        result == null)
      return null;
    return DateTime.utc(result.year, result.month, result.day);
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    ref.listen(sellerDirectoryRepositoryProvider, (previous, next) {
      if (identical(previous, next)) return;
      _account++;
      _generation++;
      _closeDateDialog();
      setState(() {
        _page = null;
        _detail = null;
        _options = null;
        _targetSeller = null;
        _targetSession = null;
        _day = null;
        _bounds = null;
        _filterOptions = null;
        _texts = const {};
        _filters = const SellerDirectoryFilters();
        _family = _channel = _from = _to = null;
        _duration = null;
        _price.clear();
        _attempts.clear();
        _busyChoice = null;
        _error = null;
        _failed = false;
      });
      _readList();
    });
    if (!_tabVisible) return const SizedBox.shrink();
    return ListView(
      key: const Key('seller-directory'),
      controller: _scroll,
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            if (_view != _View.list)
              IconButton(
                key: const Key('directory-back'),
                tooltip: t('detail.back'),
                onPressed: _busyChoice != null
                    ? null
                    : () {
                        if (_view == _View.options) {
                          _readSeller(_targetSeller!);
                        } else {
                          _readList();
                        }
                      },
                icon: const Icon(Icons.arrow_back),
              ),
            Expanded(
              child: Semantics(
                header: true,
                child: Text(
                  _view == _View.list ? t('list.title') : t('detail.title'),
                  style: Theme.of(context).textTheme.headlineSmall,
                ),
              ),
            ),
          ],
        ),
        if (_view == _View.list && _filterOptions != null && _bounds != null)
          ExpansionTile(
            key: ValueKey((
              'directory-filters',
              _account,
              _filterPanelGeneration,
            )),
            title: Text(t('filter.title')),
            leading: const Icon(Icons.tune),
            children: [_filtersView()],
          ),
        if (_loading)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (!_loading && _failed)
          SellerDirectoryRecovery(
            texts: _texts,
            message: _error,
            onRetry: _retry,
          ),
        if (!_loading && !_failed) ...[
          if (_error != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Text(_error!, key: const Key('directory-command-error')),
            ),
          if (_page != null) ...[
            if (_page!.items.isEmpty) _empty(),
            for (final seller in _page!.items) _sellerCard(seller),
            if (_page!.nextCursor != null)
              _more(() => _readList(cursor: _page!.nextCursor)),
          ],
          if (_detail != null) ...[
            _sellerHeading(_detail!.seller),
            Text(
              t(
                _detail!.sellerKind == 'trader'
                    ? 'seller.trader'
                    : 'seller.private',
              ),
            ),
            const SizedBox(height: 12),
            for (final service in _detail!.seller.services)
              _serviceCard(_detail!.seller, service),
            if (_detail!.nextCursor != null)
              _more(
                () => _readSeller(_detail!.seller, cursor: _detail!.nextCursor),
              ),
          ],
          if (_options != null) ...[
            _dayChooser(_options!),
            if (_options!.items.isEmpty) _empty(),
            for (final option in _options!.items) _optionCard(option),
            if (_options!.nextCursor != null)
              _more(
                () => _readOptions(
                  _targetSeller!,
                  _targetSession!,
                  _day!,
                  cursor: _options!.nextCursor,
                ),
              ),
          ],
        ],
      ],
    );
  }

  Widget _empty() => Padding(
    padding: const EdgeInsets.symmetric(vertical: 24),
    child: Text(t('list.empty'), key: const Key('directory-empty')),
  );

  Widget _more(VoidCallback onPressed) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 12),
    child: OutlinedButton(
      key: const Key('directory-more'),
      onPressed: _busyChoice == null ? onPressed : null,
      child: Text(t('list.next')),
    ),
  );

  Widget _sellerHeading(SellerDirectoryCard seller, {bool open = false}) => Row(
    crossAxisAlignment: CrossAxisAlignment.center,
    children: [
      ProfileWindowTrigger(
        userId: seller.profileUserId,
        semanticLabel: seller.displayName,
        child: AppAvatar(url: seller.photoUrl, size: 52),
      ),
      const SizedBox(width: 12),
      Expanded(
        child: open && seller.actions.contains('open_seller')
            ? TextButton(
                key: ValueKey('directory-name-${seller.sellerRef}'),
                style: TextButton.styleFrom(alignment: Alignment.centerLeft),
                onPressed: () => _readSeller(seller),
                child: Text(
                  seller.displayName,
                  style: Theme.of(context).textTheme.titleLarge,
                ),
              )
            : Text(
                seller.displayName,
                style: Theme.of(context).textTheme.titleLarge,
              ),
      ),
    ],
  );

  String _when(SellerDirectoryOption option) =>
      '${DateFormat('EEE d MMM yyyy', 'sv').format(option.stockholmDay)} '
      '${sessionClock(option.startsAt)}–${sessionClock(option.endsAt)} · ${t('day.zone')}';
  String _priceDuration(SellerDirectoryOption option) =>
      '${option.durationMinutes} min · ${formatKr(option.priceOre)}';

  Widget _sellerCard(SellerDirectoryCard seller) => Card(
    key: ValueKey('directory-seller-${seller.sellerRef}'),
    margin: const EdgeInsets.symmetric(vertical: 8),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _sellerHeading(seller, open: true),
          const SizedBox(height: 12),
          Text(t('card.next'), style: Theme.of(context).textTheme.labelLarge),
          const SizedBox(height: 4),
          Text(
            seller.next.title,
            style: Theme.of(context).textTheme.titleMedium,
          ),
          Text(_when(seller.next)),
          Text('${_priceDuration(seller.next)} · ${t('card.phone')}'),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (seller.actions.contains('open_seller'))
                FilledButton.tonal(
                  key: ValueKey('directory-services-${seller.sellerRef}'),
                  onPressed: () => _readSeller(seller),
                  child: Text(t('card.seller')),
                ),
              if (seller.actions.contains('open_seller'))
                OutlinedButton(
                  key: ValueKey('directory-next-${seller.sellerRef}'),
                  onPressed: () => _readOptions(
                    seller,
                    seller.next.sessionId,
                    seller.next.stockholmDay,
                  ),
                  child: Text(t('card.offer')),
                ),
            ],
          ),
        ],
      ),
    ),
  );

  Widget _serviceCard(
    SellerDirectoryCard seller,
    SellerDirectoryService service,
  ) => Card(
    key: ValueKey('directory-service-${service.sessionRef}'),
    margin: const EdgeInsets.symmetric(vertical: 8),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Semantics(
            header: true,
            child: Text(
              service.title,
              style: Theme.of(context).textTheme.titleLarge,
            ),
          ),
          if (service.categoryName != null || service.familyTitle != null)
            Text(service.categoryName ?? service.familyTitle!),
          if (service.diplomaTitle != null) Text(service.diplomaTitle!),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              for (final variant in service.variants)
                Chip(
                  label: Text(
                    '${variant.durationMinutes} min · ${formatKr(variant.priceOre)}',
                  ),
                ),
            ],
          ),
          const SizedBox(height: 8),
          Text('${t('card.next')}: ${_when(service.next)}'),
          const SizedBox(height: 8),
          if (service.actions.contains('open_times'))
            FilledButton.tonal(
              key: ValueKey('directory-times-${service.sessionRef}'),
              onPressed: () => _readOptions(
                seller,
                service.sessionRef,
                service.next.stockholmDay,
              ),
              child: Text(t('card.offer')),
            ),
        ],
      ),
    ),
  );

  Widget _optionCard(SellerDirectoryOption option) => Card(
    key: ValueKey('directory-option-${option.selectionKey}'),
    margin: const EdgeInsets.symmetric(vertical: 8),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(option.title, style: Theme.of(context).textTheme.titleMedium),
          Text(option.displayName),
          Text(_when(option)),
          Text('${_priceDuration(option)} · ${t('card.phone')}'),
          if (option.actions.contains('reserve')) ...[
            const SizedBox(height: 8),
            FilledButton(
              key: ValueKey('directory-reserve-${option.selectionKey}'),
              onPressed: _busyChoice != null ? null : () => _reserve(option),
              child: Text(t('action.reserve')),
            ),
          ],
        ],
      ),
    ),
  );

  Widget _dayChooser(SellerDirectoryOptions choices) {
    final from = _filters.fromDate == null
        ? choices.bounds.today
        : sellerDirectoryDay(_filters.fromDate!);
    final to = _filters.toDate == null
        ? choices.bounds.lastDay
        : sellerDirectoryDay(_filters.toDate!);
    final first = from.isBefore(choices.bounds.today)
        ? choices.bounds.today
        : from;
    final last = to.isAfter(choices.bounds.lastDay)
        ? choices.bounds.lastDay
        : to;
    final day = choices.selectedDay;
    return Row(
      children: [
        IconButton(
          key: const Key('directory-previous-day'),
          tooltip: t('day.previous'),
          onPressed: _busyChoice != null || !day.isAfter(first)
              ? null
              : () => _readOptions(
                  _targetSeller!,
                  _targetSession!,
                  day.subtract(const Duration(days: 1)),
                ),
          icon: const Icon(Icons.chevron_left),
        ),
        Expanded(
          child: TextButton(
            key: const Key('directory-choose-day'),
            onPressed: _busyChoice != null
                ? null
                : () async {
                    final generation = _generation;
                    final selected = await _pickDate(
                      day,
                      first,
                      last,
                      t('day.choose'),
                    );
                    if (selected != null &&
                        mounted &&
                        generation == _generation) {
                      await _readOptions(
                        _targetSeller!,
                        _targetSession!,
                        selected,
                      );
                    }
                  },
            child: Text(DateFormat('EEE d MMM yyyy', 'sv').format(day)),
          ),
        ),
        IconButton(
          key: const Key('directory-next-day'),
          tooltip: t('day.next'),
          onPressed: _busyChoice != null || !day.isBefore(last)
              ? null
              : () => _readOptions(
                  _targetSeller!,
                  _targetSession!,
                  day.add(const Duration(days: 1)),
                ),
          icon: const Icon(Icons.chevron_right),
        ),
      ],
    );
  }

  Widget _filtersView() {
    final choices = _filterOptions!;
    final bounds = _bounds!;
    return Form(
      key: _filterForm,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final width = constraints.maxWidth >= 640
              ? (constraints.maxWidth - 16) / 2
              : constraints.maxWidth;
          Widget field(Widget child) => SizedBox(width: width, child: child);
          Widget date(
            String key,
            String? value,
            void Function(String) update,
          ) => OutlinedButton.icon(
            key: ValueKey('directory-filter-$key'),
            icon: const Icon(Icons.calendar_today_outlined),
            onPressed: () async {
              final result = await _pickDate(
                value == null ? bounds.today : sellerDirectoryDay(value),
                bounds.today,
                bounds.lastDay,
                t('filter.$key'),
              );
              if (result != null && mounted)
                setState(() => update(sellerDirectoryDayKey(result)));
            },
            label: Text(
              '${t('filter.$key')}${value == null ? '' : ': $value'}',
            ),
          );
          return Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Wrap(
              spacing: 16,
              runSpacing: 12,
              children: [
                field(
                  DropdownButtonFormField<String>(
                    key: ValueKey(('directory-family', _family)),
                    initialValue: choices.families.containsKey(_family)
                        ? _family
                        : null,
                    isExpanded: true,
                    decoration: InputDecoration(labelText: t('filter.family')),
                    items: [
                      DropdownMenuItem(
                        value: null,
                        child: Text(t('filter.all')),
                      ),
                      for (final family in choices.families.entries)
                        DropdownMenuItem(
                          value: family.key,
                          child: Text(family.value),
                        ),
                    ],
                    onChanged: (value) => setState(() => _family = value),
                  ),
                ),
                field(
                  TextFormField(
                    key: const Key('directory-price'),
                    controller: _price,
                    keyboardType: TextInputType.number,
                    inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                    decoration: InputDecoration(labelText: t('filter.price')),
                    validator: (value) =>
                        value != null &&
                            value.isNotEmpty &&
                            int.tryParse(value) == null
                        ? t('error.invalid')
                        : null,
                  ),
                ),
                field(
                  DropdownButtonFormField<int>(
                    key: ValueKey(('directory-duration', _duration)),
                    initialValue: choices.durations.contains(_duration)
                        ? _duration
                        : null,
                    isExpanded: true,
                    decoration: InputDecoration(
                      labelText: t('filter.duration'),
                    ),
                    items: [
                      DropdownMenuItem(
                        value: null,
                        child: Text(t('filter.all')),
                      ),
                      for (final duration in choices.durations)
                        DropdownMenuItem(
                          value: duration,
                          child: Text('$duration'),
                        ),
                    ],
                    onChanged: (value) => setState(() => _duration = value),
                  ),
                ),
                field(
                  DropdownButtonFormField<String>(
                    key: ValueKey(('directory-channel', _channel)),
                    initialValue: choices.channels.contains(_channel)
                        ? _channel
                        : null,
                    isExpanded: true,
                    decoration: InputDecoration(labelText: t('filter.channel')),
                    items: [
                      DropdownMenuItem(
                        value: null,
                        child: Text(t('filter.all')),
                      ),
                      for (final channel in choices.channels)
                        DropdownMenuItem(
                          value: channel,
                          child: Text(t('card.phone')),
                        ),
                    ],
                    onChanged: (value) => setState(() => _channel = value),
                  ),
                ),
                field(date('from', _from, (value) => _from = value)),
                field(date('to', _to, (value) => _to = value)),
                if (_from != null && _to != null && _from!.compareTo(_to!) > 0)
                  Text(t('error.invalid')),
                FilledButton.tonal(
                  key: const Key('directory-apply'),
                  onPressed: _busyChoice != null
                      ? null
                      : () {
                          if (!_filterForm.currentState!.validate() ||
                              (_from != null &&
                                  _to != null &&
                                  _from!.compareTo(_to!) > 0))
                            return;
                          FocusScope.of(context).unfocus();
                          _filterPanelGeneration++;
                          _filters = SellerDirectoryFilters(
                            familyRef: _family,
                            maxPriceSek: int.tryParse(_price.text),
                            durationMinutes: _duration,
                            fromDate: _from,
                            toDate: _to,
                            channel: _channel,
                          );
                          _readList();
                        },
                  child: Text(t('filter.apply')),
                ),
                TextButton(
                  key: const Key('directory-reset'),
                  onPressed: _busyChoice != null
                      ? null
                      : () {
                          setState(() {
                            _family = _channel = _from = _to = null;
                            _duration = null;
                            _price.clear();
                            _filters = const SellerDirectoryFilters();
                            _filterPanelGeneration++;
                          });
                          FocusScope.of(context).unfocus();
                          _readList();
                        },
                  child: Text(t('filter.reset')),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

class SellerDirectoryRecovery extends StatelessWidget {
  const SellerDirectoryRecovery({
    super.key,
    required this.texts,
    required this.onRetry,
    this.message,
  });
  final Map<String, String> texts;
  final VoidCallback onRetry;
  final String? message;
  @override
  Widget build(BuildContext context) {
    final label = texts['marketplace.retry'];
    final body = message ?? texts['marketplace.error.unavailable'];
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.info_outline),
          if (body != null) Text(body, key: const Key('directory-error')),
          if (label != null)
            TextButton(onPressed: onRetry, child: Text(label))
          else
            TextButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh),
              label: Text(
                MaterialLocalizations.of(context).refreshIndicatorSemanticLabel,
              ),
            ),
        ],
      ),
    );
  }
}
