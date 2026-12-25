<?php

declare(strict_types=1);

// Explicit loading also allows the domain code to run without a Typecho web site.
foreach ([
    'Core/ApiError.php', 'Core/Input.php', 'Core/Database.php', 'Core/Users.php', 'Core/Usage.php',
    'Sign/Rules.php', 'Sign/Formatter.php', 'Sign/Service.php',
    'Diary/Rules.php', 'Diary/Service.php', 'Core/Todo.php',
    'Node/Demand.php', 'Node/Service.php', 'Core/Api.php',
] as $file) {
    require_once __DIR__ . '/' . $file;
}
