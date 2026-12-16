"""The event relay of the papaia add-on espocrm (service espocrm-bridge).

`relay` takes EspoCRM's signed webhooks on the add-on's internal network and
delivers the catalog events of the entry `espocrm.crm` as signed CloudEvents
(contract generation 23 of the papaia core). Standard library only.
"""
