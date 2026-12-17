<?php
/*
 * papaia-addon-espocrm — make the currency settings consistent before a rebuild.
 *
 * The installer writes ESPOCRM_DEFAULT_CURRENCY as defaultCurrency but keeps
 * currencyList and baseCurrency at USD. A rebuild then fails (the currency
 * table needs a rate for the default currency), so this runs before it.
 * A list someone extended in the UI keeps its entries.
 */

include 'bootstrap.php';

use Espo\Core\Application;
use Espo\Core\Utils\Config;
use Espo\Core\Utils\Config\ConfigWriter;

$app = new Application();
$container = $app->getContainer();
$config = $container->getByClass(Config::class);

$default = (string) $config->get('defaultCurrency', '');
$list = (array) $config->get('currencyList', []);
$base = (string) $config->get('baseCurrency', '');
$rates = (array) $config->get('currencyRates', []);

if ($default === '' || in_array($default, $list, true)) {
    exit(0);
}

// ConfigWriter is no container service; the injectable factory makes it.
$writer = $app->getInjectableFactory()->create(ConfigWriter::class);

if ($list === ['USD'] && $base === 'USD') {
    $writer->setMultiple(['currencyList' => [$default], 'baseCurrency' => $default]);
    fwrite(STDERR, "[papaia-espocrm] currency set to {$default}\n");
} else {
    $rates[$default] = $rates[$default] ?? 1.0;
    $writer->setMultiple([
        'currencyList' => array_values(array_merge($list, [$default])),
        'currencyRates' => $rates,
    ]);
    fwrite(STDERR, "[papaia-espocrm] currency {$default} added; check its rate in the administration\n");
}

$writer->save();
