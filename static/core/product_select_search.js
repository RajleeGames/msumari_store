(() => {
    'use strict';

    /*
    |--------------------------------------------------------------------------
    | PRODUCT SEARCHABLE DROPDOWN
    |--------------------------------------------------------------------------
    |
    | Automatically detects product selects such as:
    |
    | name="product"
    | name="product_id"
    | items-0-product
    | lines-0-product
    |
    | You can also manually enable any dropdown using:
    |
    | data-product-search="true"
    |
    */

    const PRODUCT_SELECT_NAMES = new Set([
        'product',
        'product_id',
    ]);


    /*
    |--------------------------------------------------------------------------
    | Check if select is a product dropdown
    |--------------------------------------------------------------------------
    */

    function isProductSelect(select) {
        if (!(select instanceof HTMLSelectElement)) {
            return false;
        }

        /*
         * Manually forced searchable dropdown.
         */
        if (select.dataset.productSearch === 'true') {
            return true;
        }

        const name = String(
            select.name || ''
        )
            .trim()
            .toLowerCase();

        /*
         * Normal:
         *
         * name="product"
         * name="product_id"
         */
        if (PRODUCT_SELECT_NAMES.has(name)) {
            return true;
        }

        /*
         * Django formsets:
         *
         * items-0-product
         * purchase-0-product
         * lines-3-product
         */
        return /(^|[-_])product(?:_id)?$/i.test(name);
    }


    /*
    |--------------------------------------------------------------------------
    | Find existing Msumari custom dropdown
    |--------------------------------------------------------------------------
    */

    function getEnhancedParts(select) {
        const wrap = select.nextElementSibling;

        if (
            !wrap ||
            !wrap.classList.contains('mfp-select')
        ) {
            return null;
        }

        const button = wrap.querySelector(
            '.mfp-select-button'
        );

        const menu = wrap.querySelector(
            '.mfp-select-menu'
        );

        if (!button || !menu) {
            return null;
        }

        return {
            wrap,
            button,
            menu,
        };
    }


    /*
    |--------------------------------------------------------------------------
    | Normalize text
    |--------------------------------------------------------------------------
    */

    function normalizeText(value) {
        return String(value || '')
            .toLocaleLowerCase()
            .trim();
    }


    /*
    |--------------------------------------------------------------------------
    | Filter product options
    |--------------------------------------------------------------------------
    */

    function filterOptions(menu, query) {
        const search = normalizeText(query);

        const options = [
            ...menu.querySelectorAll(
                '.mfp-select-option'
            ),
        ];

        let visibleCount = 0;

        options.forEach((option) => {
            const optionText = normalizeText(
                option.textContent
            );

            const match =
                !search ||
                optionText.includes(search);

            option.hidden = !match;

            if (
                match &&
                !option.disabled
            ) {
                visibleCount += 1;
            }
        });

        const emptyMessage =
            menu.querySelector(
                '.mfp-product-search-empty'
            );

        if (emptyMessage) {
            emptyMessage.hidden =
                visibleCount > 0;
        }
    }


    /*
    |--------------------------------------------------------------------------
    | Add search box
    |--------------------------------------------------------------------------
    */

    function createSearchBox(menu) {
        /*
         * Do not create twice.
         */
        if (
            menu.querySelector(
                '.mfp-product-search-box'
            )
        ) {
            return;
        }


        /*
         * Search wrapper
         */
        const searchBox =
            document.createElement('div');

        searchBox.className =
            'mfp-product-search-box';


        /*
         * Search input
         */
        const input =
            document.createElement('input');

        input.type = 'search';

        input.className =
            'mfp-product-search-input';

        input.placeholder =
            'Search product...';

        input.autocomplete = 'off';

        input.spellcheck = false;

        input.setAttribute(
            'aria-label',
            'Search products'
        );


        /*
         * Empty result message
         */
        const emptyMessage =
            document.createElement('div');

        emptyMessage.className =
            'mfp-product-search-empty';

        emptyMessage.textContent =
            'No product found';

        emptyMessage.hidden = true;


        /*
         * Add to menu
         */
        searchBox.appendChild(input);

        menu.prepend(searchBox);

        menu.appendChild(emptyMessage);


        /*
         * Important:
         *
         * app.js closes dropdown when document
         * receives a click.
         *
         * So don't allow clicks in search
         * input to reach document.
         */
        searchBox.addEventListener(
            'mousedown',
            (event) => {
                event.stopPropagation();
            }
        );

        searchBox.addEventListener(
            'click',
            (event) => {
                event.stopPropagation();
            }
        );

        input.addEventListener(
            'mousedown',
            (event) => {
                event.stopPropagation();
            }
        );

        input.addEventListener(
            'click',
            (event) => {
                event.stopPropagation();
            }
        );


        /*
         * Search while typing.
         */
        input.addEventListener(
            'input',
            () => {
                filterOptions(
                    menu,
                    input.value
                );
            }
        );


        /*
         * Keyboard handling.
         */
        input.addEventListener(
            'keydown',
            (event) => {

                /*
                 * Prevent form submit while
                 * pressing Enter in search.
                 */
                if (event.key === 'Enter') {
                    event.preventDefault();
                }


                /*
                 * Escape clears search.
                 */
                if (event.key === 'Escape') {
                    input.value = '';

                    filterOptions(
                        menu,
                        ''
                    );
                }
            }
        );
    }


    /*
    |--------------------------------------------------------------------------
    | Install search on one product select
    |--------------------------------------------------------------------------
    */

    function installProductSearch(select) {
        if (!isProductSelect(select)) {
            return;
        }

        const parts =
            getEnhancedParts(select);

        if (!parts) {
            return;
        }

        const {
            wrap,
            button,
            menu,
        } = parts;


        /*
         * Mark wrapper.
         */
        wrap.classList.add(
            'has-product-search'
        );


        /*
         * Ensure search box exists.
         */
        function ensureSearchBox() {
            createSearchBox(menu);
        }

        ensureSearchBox();


        /*
        |--------------------------------------------------------------------------
        | Existing app.js rebuilds select options
        |--------------------------------------------------------------------------
        |
        | For example Opening Stock changes the Stock Unit
        | dropdown after choosing a product.
        |
        | app.js may completely rebuild .mfp-select-menu.
        |
        | So watch the menu and recreate the search input
        | automatically if needed.
        |
        */

        const menuObserver =
            new MutationObserver(() => {

                ensureSearchBox();

            });

        menuObserver.observe(
            menu,
            {
                childList: true,
            }
        );


        /*
        |--------------------------------------------------------------------------
        | When dropdown opens
        |--------------------------------------------------------------------------
        */

        button.addEventListener(
            'click',
            () => {

                /*
                 * Let existing app.js finish
                 * opening dropdown first.
                 */
                window.setTimeout(
                    () => {

                        if (
                            !wrap.classList.contains(
                                'open'
                            )
                        ) {
                            return;
                        }

                        ensureSearchBox();

                        const input =
                            menu.querySelector(
                                '.mfp-product-search-input'
                            );

                        if (!input) {
                            return;
                        }


                        /*
                         * Start clean each time
                         * dropdown opens.
                         */
                        input.value = '';

                        filterOptions(
                            menu,
                            ''
                        );


                        /*
                         * Automatically put cursor
                         * inside search box.
                         */
                        input.focus();

                    },
                    0
                );
            }
        );


        /*
         * Mark complete.
         */
        select.dataset.productSearchReady =
            'true';
    }


    /*
    |--------------------------------------------------------------------------
    | Initialize all product selects
    |--------------------------------------------------------------------------
    */

    function initializeProductSearch() {
        const selects =
            document.querySelectorAll(
                'select.form-control'
            );

        selects.forEach((select) => {

            if (
                select.dataset
                    .productSearchReady === 'true'
            ) {
                return;
            }

            installProductSearch(select);

        });
    }


    /*
    |--------------------------------------------------------------------------
    | Start
    |--------------------------------------------------------------------------
    */

    document.addEventListener(
        'DOMContentLoaded',
        () => {

            /*
             * Your existing app.js runs first
             * and creates .mfp-select.
             *
             * Then we enhance product selects.
             */
            initializeProductSearch();


            /*
            |--------------------------------------------------------------------------
            | Future dynamic product dropdowns
            |--------------------------------------------------------------------------
            |
            | If later we add formsets or dynamically add rows,
            | their product dropdowns will automatically get search.
            |
            */

            const pageObserver =
                new MutationObserver(() => {

                    initializeProductSearch();

                });

            pageObserver.observe(
                document.body,
                {
                    childList: true,
                    subtree: true,
                }
            );

        }
    );

})();