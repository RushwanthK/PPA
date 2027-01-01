-- PPA demo data: about six months of made-up finances for ONE demo user.
--
-- 1. Register the demo user in the app first (this script never creates a login).
-- 2. Put that username in the line below, then run the whole file:
--      Docker:    docker exec -i ppa-postgres-container psql -U postgresdocker -d portfoliodocker < scripts/demo_data.sql
--      Supabase:  paste it into the SQL Editor and run it
--
-- Run it again before a demo to move all the dates up to today: it replaces the demo user's
-- own data and nobody else's. It stops, changing nothing, if the user does not exist or has
-- an account whose name does not start with "Demo " (so a real account cannot be wiped).
-- Everything happens in one statement: if any part fails, nothing is saved.
--
-- The dashboard may show old numbers for up to 15 minutes (it is cached).

SELECT set_config('ppa.demo_user', 'demo_user', false);   -- <<< the demo username

DO $$
DECLARE
    v_user    integer;
    v_now     timestamp := now() AT TIME ZONE 'Asia/Kolkata';      -- events are written in India time
    v_first   date := (date_trunc('month', now() AT TIME ZONE 'Asia/Kolkata') - interval '6 months')::date;
    v_others  integer;
    v_id      integer;
    v_link    integer;
    v_balance double precision;
    v_bill    double precision;
    v_utc     timestamp;
    v_cycle   date;
    e         record;
BEGIN
    SELECT id INTO v_user FROM "user" WHERE name = current_setting('ppa.demo_user');
    IF v_user IS NULL THEN
        RAISE EXCEPTION 'No user named "%". Register it in the app first.', current_setting('ppa.demo_user');
    END IF;
    SELECT count(*) INTO v_others FROM (
        SELECT name FROM bank WHERE user_id = v_user
        UNION ALL SELECT name FROM saving WHERE user_id = v_user
        UNION ALL SELECT name FROM asset WHERE user_id = v_user
        UNION ALL SELECT name FROM credit_card WHERE user_id = v_user) a
    WHERE name NOT LIKE 'Demo %';
    IF v_others > 0 THEN
        RAISE EXCEPTION 'User "%" has % account(s) this script did not create. Nothing was changed.',
            current_setting('ppa.demo_user'), v_others;
    END IF;

    DELETE FROM "transaction" WHERE user_id = v_user;
    DELETE FROM saving        WHERE user_id = v_user;      -- before bank: savings point to a bank
    DELETE FROM asset         WHERE user_id = v_user;
    DELETE FROM credit_card   WHERE user_id = v_user;
    DELETE FROM bank          WHERE user_id = v_user;

    -- Accounts, with their opening balances.
    INSERT INTO bank (name, user_id, balance) VALUES
        ('Demo HDFC Bank', v_user, 60000), ('Demo SBI Bank', v_user, 25000);
    INSERT INTO saving (name, user_id, bank_id, balance)
        SELECT s.name, v_user, b.id, 0
        FROM (VALUES ('Demo Emergency Fund', 'Demo HDFC Bank'), ('Demo Travel Fund', 'Demo SBI Bank')) s(name, bank)
        JOIN bank b ON b.name = s.bank AND b.user_id = v_user;
    INSERT INTO asset (name, user_id, platform, category, balance) VALUES
        ('Demo Nifty 50 Index Fund', v_user, 'Groww',   'Mutual Funds',   45000),
        ('Demo Reliance Shares',     v_user, 'Zerodha', 'Stocks',         32000),
        ('Demo EPF Account',         v_user, 'EPFO',    'Provident Fund', 185000),
        ('Demo SBI Fixed Deposit',   v_user, 'SBI',     'FD',             50000);
    INSERT INTO credit_card (name, user_id, billing_cycle_start, "limit", used, billed_unpaid, unbilled_spends) VALUES
        ('Demo HDFC Credit Card',   v_user, 5,  150000, 0, 0, 0),
        ('Demo Amazon ICICI Card',  v_user, 15, 80000,  0, 0, 0);

    -- What happened, in India time. kind: income, expense (bank); deposit, withdraw (savings, asset);
    -- card (card expense); bill (pay a card's last bill from the bank).
    CREATE TEMP TABLE demo_events (seq serial, at timestamp, kind text, account text,
                                   amount double precision, description text, category text, link text);

    -- Every month.
    INSERT INTO demo_events (at, kind, account, amount, description, category, link)
    SELECT v_first + make_interval(months => m, days => d.day - 1, hours => d.hour, mins => (m * 13 + d.day * 7) % 60),
           d.kind, d.account,
           CASE WHEN d.varies THEN round(d.amount * (1 + ((m * 5 + d.day) % 9 - 4) / 40.0)) ELSE d.amount END,
           d.description, d.category, d.link
    FROM generate_series(0, 6) m
    CROSS JOIN (VALUES
        ( 1, 10, 'income',   'Demo HDFC Bank',           95000, false, 'Salary - TechNova Solutions',   'Salary',        NULL),
        ( 1, 11, 'deposit',  'Demo EPF Account',          3600, false, 'Monthly EPF contribution',      'Provident Fund', NULL),
        ( 2, 10, 'expense',  'Demo HDFC Bank',           24000, false, 'House rent',                    'Rent',          NULL),
        ( 3, 11, 'expense',  'Demo HDFC Bank',           10000, false, 'SIP - Nifty 50 index fund',     'Investment',    NULL),
        ( 3, 11, 'deposit',  'Demo Nifty 50 Index Fund', 10000, false, 'Monthly SIP',                   'Investment',    NULL),
        ( 4, 12, 'expense',  'Demo HDFC Bank',           15000, false, 'Transfer to SBI',               'Transfer',      NULL),
        ( 4, 12, 'income',   'Demo SBI Bank',            15000, false, 'Transfer from HDFC',            'Transfer',      NULL),
        ( 5, 13, 'deposit',  'Demo Emergency Fund',       8000, false, 'Monthly emergency saving',      'Savings',       NULL),
        ( 6, 13, 'deposit',  'Demo Travel Fund',          4000, false, 'Saving for a trip',             'Savings',       NULL),
        ( 6, 18, 'expense',  'Demo HDFC Bank',            1850, true,  'Electricity bill - BESCOM',     'Utilities',     NULL),
        ( 7, 18, 'expense',  'Demo HDFC Bank',             943, false, 'Airtel Fiber broadband',        'Utilities',     NULL),
        -- Daily spending from SBI
        ( 5, 19, 'expense',  'Demo SBI Bank',             2450, true,  'DMart groceries',               'Groceries',     NULL),
        ( 9, 18, 'expense',  'Demo SBI Bank',             1500, false, 'Indian Oil petrol',             'Fuel',          NULL),
        (16, 19, 'expense',  'Demo SBI Bank',              780, true,  'Vegetables and fruits',         'Groceries',     NULL),
        (21, 20, 'expense',  'Demo SBI Bank',              420, true,  'Swiggy dinner',                 'Food',          NULL),
        (27,  9, 'expense',  'Demo SBI Bank',              500, false, 'Metro card recharge',           'Travel',        NULL),
        -- Cards
        ( 3, 20, 'card',     'Demo HDFC Credit Card',      560, true,  'Swiggy order',                  'Food',          NULL),
        ( 8, 17, 'card',     'Demo HDFC Credit Card',     1980, true,  'BigBasket order',               'Groceries',     NULL),
        (11, 13, 'card',     'Demo HDFC Credit Card',      385, true,  'Zomato lunch',                  'Food',          NULL),
        (14,  9, 'card',     'Demo HDFC Credit Card',      649, false, 'Netflix subscription',          'Entertainment', NULL),
        (17, 19, 'card',     'Demo HDFC Credit Card',      720, true,  'Uber rides',                    'Travel',        NULL),
        (20, 20, 'card',     'Demo HDFC Credit Card',      690, true,  'Zomato dinner',                 'Food',          NULL),
        (24, 16, 'card',     'Demo HDFC Credit Card',     2300, true,  'Myntra clothes',                'Shopping',      NULL),
        (26, 21, 'card',     'Demo HDFC Credit Card',     1450, true,  'Truffles - dinner with friends', 'Food',         NULL),
        ( 4, 15, 'card',     'Demo Amazon ICICI Card',    1350, true,  'Amazon household items',        'Shopping',      NULL),
        (19, 18, 'card',     'Demo Amazon ICICI Card',     870, true,  'Blinkit groceries',             'Groceries',     NULL),
        (23, 17, 'card',     'Demo Amazon ICICI Card',     780, true,  'BookMyShow movie tickets',      'Entertainment', NULL),
        -- Card bills, paid from HDFC
        (18, 11, 'bill',     'Demo HDFC Bank',               0, false, 'HDFC credit card bill',         'CC Bill',       'Demo HDFC Credit Card'),
        ( 5, 11, 'bill',     'Demo HDFC Bank',               0, false, 'Amazon ICICI card bill',        'CC Bill',       'Demo Amazon ICICI Card')
    ) d(day, hour, kind, account, amount, varies, description, category, link);

    -- Once. m = months after the first month; the trip is two months ago.
    INSERT INTO demo_events (at, kind, account, amount, description, category)
    SELECT v_first + make_interval(months => o.m, days => o.day - 1, hours => o.hour),
           o.kind, o.account, o.amount, o.description, o.category
    FROM (VALUES
        (0, 22, 15, 'expense',  'Demo SBI Bank',           640, 'Apollo Pharmacy medicines',     'Health'),
        (1, 12, 16, 'card',     'Demo HDFC Credit Card', 28990, 'Croma washing machine',         'Shopping'),
        (2, 10, 12, 'expense',  'Demo HDFC Bank',        14500, 'Health insurance premium',      'Insurance'),
        (2, 15, 11, 'expense',  'Demo HDFC Bank',         8000, 'Bought Reliance shares',        'Investment'),
        (2, 15, 11, 'deposit',  'Demo Reliance Shares',   8000, 'Bought 3 shares',               'Investment'),
        (3,  9, 17, 'income',   'Demo HDFC Bank',        22000, 'Freelance website project',     'Freelance'),
        (3, 12, 12, 'expense',  'Demo HDFC Bank',        50000, 'Added to SBI fixed deposit',    'Investment'),
        (3, 12, 12, 'deposit',  'Demo SBI Fixed Deposit', 50000, 'New fixed deposit, 1 year',    'Investment'),
        (3, 25, 18, 'card',     'Demo Amazon ICICI Card', 3200, 'Birthday gift for sister',      'Gifts'),
        (4,  6, 21, 'card',     'Demo HDFC Credit Card',  9800, 'Goa trip - flight tickets',     'Travel'),
        (4, 10, 10, 'withdraw', 'Demo Travel Fund',      15000, 'Moved to SBI for a holiday',    'Transfer'),
        (4, 13, 14, 'card',     'Demo HDFC Credit Card', 12400, 'Goa trip - hotel, 3 nights',    'Travel'),
        (4, 13, 16, 'expense',  'Demo SBI Bank',          1800, 'Goa trip - scooter rent',       'Travel'),
        (4, 13, 21, 'expense',  'Demo SBI Bank',          2350, 'Goa trip - seafood dinner',     'Food'),
        (4, 14, 13, 'expense',  'Demo SBI Bank',          1280, 'Goa trip - beach shack lunch',  'Food'),
        (4, 15, 11, 'expense',  'Demo SBI Bank',          3000, 'Goa trip - water sports',       'Entertainment'),
        (4, 20, 12, 'income',   'Demo SBI Bank',          9000, 'Rahul paid his Goa trip share', 'Repayment'),
        (5, 10, 14, 'income',   'Demo HDFC Bank',         5000, 'Sold Reliance shares',          'Investment'),
        (5, 10, 14, 'withdraw', 'Demo Reliance Shares',   5000, 'Sold 2 shares',                 'Investment'),
        (5, 12, 17, 'expense',  'Demo SBI Bank',          4200, 'Laptop repair',                 'Electronics'),
        (5, 28, 15, 'expense',  'Demo SBI Bank',           310, 'Apollo Pharmacy medicines',     'Health')
    ) o(m, day, hour, kind, account, amount, description, category);

    -- Apply them in order, with the same rules as the app.
    FOR e IN SELECT * FROM demo_events WHERE at <= v_now ORDER BY at, seq LOOP
        v_utc := (e.at AT TIME ZONE 'Asia/Kolkata') AT TIME ZONE 'UTC';      -- the app stores UTC

        IF e.kind = 'bill' THEN
            -- Everything spent before the card's latest billing day, minus what was already paid.
            SELECT c.id, CASE WHEN extract(day FROM v_utc) >= c.billing_cycle_start
                              THEN date_trunc('month', v_utc)::date ELSE (date_trunc('month', v_utc) - interval '1 month')::date END
                         + c.billing_cycle_start - 1
                INTO v_link, v_cycle FROM credit_card c WHERE c.name = e.link AND c.user_id = v_user;
            SELECT coalesce(sum(abs(amount)) FILTER (WHERE amount < 0 AND date < v_cycle), 0)
                   - coalesce(sum(amount) FILTER (WHERE amount > 0), 0)
                INTO v_bill FROM "transaction" WHERE credit_card_id = v_link;
            CONTINUE WHEN v_bill <= 0;
            INSERT INTO "transaction" (user_id, amount, date, description, category, transaction_type, type,
                                       credit_card_id, is_payment, is_billed)
                VALUES (v_user, v_bill, v_utc, 'Bill payment from HDFC Bank', 'CC Bill', 'payment',
                        'credit_card_transaction', v_link, true, true);
            UPDATE credit_card SET last_payment_date = v_utc, last_payment_amount = v_bill WHERE id = v_link;
            e.kind := 'expense';
            e.amount := v_bill;
        END IF;

        IF e.kind IN ('income', 'expense') THEN
            UPDATE bank SET balance = balance + CASE e.kind WHEN 'income' THEN e.amount ELSE -e.amount END
                WHERE name = e.account AND user_id = v_user RETURNING id, balance INTO STRICT v_id, v_balance;
            INSERT INTO "transaction" (user_id, amount, date, description, category, transaction_type, type, bank_id, bank_balance_after)
                VALUES (v_user, e.amount, v_utc, e.description, e.category, e.kind, 'bank_transaction', v_id, v_balance);

        ELSIF e.kind = 'card' THEN
            SELECT id INTO STRICT v_id FROM credit_card WHERE name = e.account AND user_id = v_user;
            v_balance := 0;
            INSERT INTO "transaction" (user_id, amount, date, description, category, transaction_type, type,
                                       credit_card_id, is_payment, is_billed)
                VALUES (v_user, -e.amount, v_utc, e.description, e.category, 'expense', 'credit_card_transaction', v_id, false, false);

        ELSIF EXISTS (SELECT 1 FROM saving WHERE name = e.account AND user_id = v_user) THEN
            -- Money moves between the savings account and its bank.
            UPDATE saving SET balance = balance + CASE e.kind WHEN 'deposit' THEN e.amount ELSE -e.amount END
                WHERE name = e.account AND user_id = v_user RETURNING id, bank_id, balance INTO STRICT v_id, v_link, v_balance;
            INSERT INTO "transaction" (user_id, amount, date, description, category, transaction_type, type, saving_id, saving_balance_after)
                VALUES (v_user, e.amount, v_utc, e.description, e.category,
                        CASE e.kind WHEN 'deposit' THEN 'deposit' ELSE 'withdrawal' END, 'saving_transaction', v_id, v_balance);
            UPDATE bank SET balance = balance + CASE e.kind WHEN 'deposit' THEN -e.amount ELSE e.amount END
                WHERE id = v_link RETURNING least(balance, v_balance) INTO v_balance;

        ELSE
            UPDATE asset SET balance = balance + CASE e.kind WHEN 'deposit' THEN e.amount ELSE -e.amount END
                WHERE name = e.account AND user_id = v_user RETURNING id, balance INTO STRICT v_id, v_balance;
            INSERT INTO "transaction" (user_id, amount, date, description, category, transaction_type, type, asset_id, asset_balance_after)
                VALUES (v_user, e.amount, v_utc, e.description, e.category, e.kind, 'asset_transaction', v_id, v_balance);
        END IF;

        IF v_balance < 0 THEN
            RAISE EXCEPTION '"%" would go below zero at "%".', e.account, e.description;
        END IF;
    END LOOP;

    -- Card totals as of today, the same way the app's "process billing" works them out.
    FOR e IN SELECT id, billing_cycle_start, name, "limit" FROM credit_card WHERE user_id = v_user LOOP
        v_utc := now() AT TIME ZONE 'UTC';
        v_cycle := CASE WHEN extract(day FROM v_utc) >= e.billing_cycle_start
                        THEN date_trunc('month', v_utc)::date ELSE (date_trunc('month', v_utc) - interval '1 month')::date END
                   + e.billing_cycle_start - 1;
        UPDATE "transaction" SET is_billed = (amount > 0 OR date < v_cycle) WHERE credit_card_id = e.id;
        UPDATE credit_card c SET
            billed_unpaid   = greatest(t.billed - t.paid, 0),
            unbilled_spends = t.unbilled - greatest(t.paid - t.billed, 0),
            used            = t.billed + t.unbilled - t.paid
        FROM (SELECT coalesce(sum(-amount) FILTER (WHERE amount < 0 AND date < v_cycle), 0) AS billed,
                     coalesce(sum(-amount) FILTER (WHERE amount < 0 AND date >= v_cycle), 0) AS unbilled,
                     coalesce(sum(amount) FILTER (WHERE amount > 0), 0) AS paid
              FROM "transaction" WHERE credit_card_id = e.id) t
        WHERE c.id = e.id;
    END LOOP;

    DROP TABLE demo_events;
END $$;

-- The result, and known answers to check the AI assistant against in a demo.
WITH u AS (SELECT id FROM "user" WHERE name = current_setting('ppa.demo_user')),
     spent AS (SELECT abs(t.amount) AS amount, t.description, t.category, t.date
               FROM "transaction" t JOIN u ON t.user_id = u.id WHERE t.transaction_type = 'expense')
SELECT * FROM (
    SELECT 1 AS "#", 'Transactions added' AS item, count(*)::numeric AS value FROM "transaction" t JOIN u ON t.user_id = u.id
    UNION ALL SELECT 2, 'Money in banks', sum(balance)::numeric FROM bank JOIN u ON user_id = u.id
    UNION ALL SELECT 3, 'Savings', sum(balance)::numeric FROM saving JOIN u ON user_id = u.id
    UNION ALL SELECT 4, 'Assets', sum(balance)::numeric FROM asset JOIN u ON user_id = u.id
    UNION ALL SELECT 5, 'Credit card dues', sum(used)::numeric FROM credit_card JOIN u ON user_id = u.id
    UNION ALL SELECT 6, 'Ask: how much did I spend on online food orders?', sum(amount)::numeric FROM spent WHERE description ~* 'swiggy|zomato'
    UNION ALL SELECT 7, 'Ask: how much did the Goa trip cost?', sum(amount)::numeric FROM spent WHERE description ~* 'goa'
    UNION ALL SELECT 8, 'Ask: how much did I spend on groceries?', sum(amount)::numeric FROM spent WHERE category = 'Groceries'
    UNION ALL SELECT 9, 'Ask: what was my biggest expense?  (rent is paid monthly)', max(amount)::numeric FROM spent
        WHERE category NOT IN ('Investment', 'Transfer', 'CC Bill')
) r ORDER BY 1;
