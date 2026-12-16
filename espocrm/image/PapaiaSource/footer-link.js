// papaia-addon-espocrm — link to the source code in EspoCRM's footer.
//
// The image is a modified version of EspoCRM, so everyone who uses it over the
// network is offered its source (AGPL, section 13). EspoCRM loads this file
// through metadata app/client.json and keeps its own footer line, which names
// EspoCRM and links espocrm.com (section 7(b)); the link is added behind it.
// The build fills in the address: the build files at the commit of this image.
//
// The sign-in page shows the same footer without the link: the address leads
// to the exact version, which only signed-in people need to see.
require(['views/site/footer'], View => {
    const afterRender = View.prototype.afterRender;

    View.prototype.afterRender = function () {
        if (afterRender) {
            afterRender.call(this);
        }

        const line = this.element && this.element.querySelector('p');

        if (!line || !this.getUser().id) {
            return;
        }

        const link = document.createElement('a');

        link.href = '@RECIPE_URL@';
        link.target = '_blank';
        link.rel = 'noopener';
        link.dataset.name = 'papaia-source';
        link.textContent = this.translate('papaiaSourceCode', 'labels', 'Global');

        line.append(' · ', link);
    };
});
