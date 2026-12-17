API reference
=============

Client
------

.. autoclass:: bancaditalia.BdIClient
   :members:
   :undoc-members:
   :show-inheritance:
   :exclude-members: distribution, project_url, default_base_url,
      default_timeout, rate_limit, retry_policy, logger, error_class,
      response_encoding, force_user_agent

.. autodata:: bancaditalia.client.PUBLICATIONS
   :no-value:

.. autodata:: bancaditalia.client.RATE_LIMIT
   :no-value:

Data objects
------------

.. autoclass:: bancaditalia.Export
   :members:

Exceptions
----------

.. autoexception:: bancaditalia.BdIError
   :show-inheritance:

.. autoexception:: bancaditalia.BdIHTTPError
   :show-inheritance:

.. autoexception:: bancaditalia.NotFoundError
   :show-inheritance:

.. autoexception:: bancaditalia.BlockedError
   :show-inheritance:

Command line
------------

.. autofunction:: bancaditalia.cli.main

.. autofunction:: bancaditalia.cli.cli
